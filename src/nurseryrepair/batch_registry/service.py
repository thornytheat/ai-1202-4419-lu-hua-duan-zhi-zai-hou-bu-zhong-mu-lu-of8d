"""批次台账与批次报价的对外服务。

典型直接使用方式（与仓库其他模块测试同构）::

    ledger = NurseryLedger(path)
    registry = BatchRegistry(load_settings())
    with ledger.transaction(writing=True) as tx:
        registry.register(tx, registration_document)
        registry.apply_mappings(tx, mapping_document)
    quote = registry.quote(ledger, inquiry_document, 'reader', clock=lambda: now)
    again = registry.read_receipt(ledger, 'reader', quote['request_id'])

报价按苗圃实物批次给出；并发补登的同一批次只算一份库存；批号对应关系
补正后新报价按新关系解析，旧报价回读始终是签发时的批次依据；撤回后的
旧序号记录无法复活对应关系；证据不全的存疑量由
``coverage_planning.batch_allocation`` 决定保守可报数。
"""

from time import time

from ..storage import Problem
from ..coverage_planning.batch_allocation import BatchSupply, decide_batch_offers
from .contracts import BatchQuoteRequest
from .inventory import aggregate_batches, store_registrations
from .mapping import BatchMappingRegistry
from .receipts import (assemble_receipt, find_receipt, request_digest,
                        require_receipt, save_receipt)


class BatchRegistry:
    def __init__(self, settings=None):
        self.settings = settings or {}
        self.mappings = BatchMappingRegistry()

    # ---- 管理写入（签名与 NurseryDesk.manage 的命令端点一致） ----

    def register(self, tx, form):
        """接收一批补登记录：坏行隔离，同号重试幂等，同批多行去重留待聚合。"""
        from .contracts import BatchRegistration
        rows = []
        rejected = []
        for row, raw in enumerate(form.get('rows') or (), start=1):
            try:
                rows.append((row, BatchRegistration.read(raw)))
            except Problem as error:
                rejected.append({'row': row, 'reason': error.code})
        inserted, duplicates, conflicts, total = store_registrations(tx, rows)
        for row, registration_id in conflicts:
            rejected.append({'row': row, 'reason': 'conflicting_registration', 'registration_id': registration_id})
        rejected.sort(key=lambda item: item['row'])
        return {'stream': 'batch_registrations', 'accepted': len(rows), 'inserted': inserted,
                'duplicates': duplicates, 'stored': total, 'rejected': rejected}

    def apply_mappings(self, tx, form):
        """补正/撤回批号对应关系（带序号游标与墓碑语义）。"""
        return self.mappings.apply_changes(tx, form)

    # ---- 配苗报价 ----

    def quote_on_journal(self, tx, request, issued=None):
        mapping_marker, mapping_state = self.mappings.at(tx, request.at)
        filters = {'district': request.district, 'category': request.category,
                   'batch_id': (request.batch_id,) if request.batch_id else None,
                   'batch_code': (request.batch_code,) if request.batch_code else None}
        batches, diagnostics = aggregate_batches(tx, request.at, mapping_state, filters)
        supplies = tuple(BatchSupply.from_view(batch) for batch in batches)
        decision = decide_batch_offers(supplies, request.amount, request.limit, self.settings)
        return assemble_receipt(request, decision, diagnostics, mapping_marker, mapping_state,
                                self.settings, issued or request.at)

    def quote(self, ledger, form, actor='reader', clock=None):
        clock = clock or (lambda: int(time()))
        now = clock()
        request = BatchQuoteRequest.read(form, actor, now, self.settings)
        digest = request_digest(request)
        with ledger.transaction(writing=True) as tx:
            existing = find_receipt(tx, request.actor, request.request_id)
            if existing is not None:
                token, stored = existing
                if token != digest:
                    raise Problem('request_conflict', 'same batch request_id with different parameters', 409)
                return stored
            receipt = self.quote_on_journal(tx, request, now)
            save_receipt(tx, request.actor, request.request_id, digest, receipt, now)
            return receipt

    def read_receipt(self, ledger, actor, request_id):
        from ..storage import key
        principal = key(actor, 'actor')
        with ledger.transaction() as tx:
            return require_receipt(tx, principal, key(request_id, 'request_id'))

    def overview(self, ledger, at=None):
        with ledger.transaction() as tx:
            mapping_marker, state = self.mappings.at(tx, at if at is not None else (clock_now()))
            batches, diagnostics = aggregate_batches(tx, at if at is not None else clock_now(), state)
            return {'mapping_edition': mapping_marker, 'mapping_codes': len(state),
                    'active_mapping_codes': len(diagnostics['mapping_codes_active']),
                    'physical_batches': len(batches),
                    'unresolved_registrations': len(diagnostics['unresolved_registrations']),
                    'quarantined_batches': len(diagnostics['excluded_quarantine'])}


def clock_now():
    return int(time())


# 语义化别名，便于按“批次报价服务”的命名习惯导入。
BatchQuoteService = BatchRegistry
BatchRegistrationService = BatchRegistry
BatchLedger = BatchRegistry
BatchRegister = BatchRegistry
BatchQuoteDesk = BatchRegistry
BatchQuoteRegistry = BatchRegistry


def quote_batch(ledger, form, settings=None, actor='reader', clock=None):
    """模块级便捷入口：构造台账服务并签发一张实物批次报价。"""
    return BatchRegistry(settings).quote(ledger, form, actor, clock)
