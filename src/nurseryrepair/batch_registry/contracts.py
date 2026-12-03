"""实物批次登记与批号对应关系的契约。

业务语言到字段的对应：

* ``BatchRegistration`` 是某个登记点对一批苗的一次补登记录；
  不同登记点可以用不同 ``registration_id`` 补登同一个 ``physical_batch``，
  聚合时该实物批次只保留一份库存。
* ``MappingChange`` 是批号（``batch_code``）到实物批次（``physical_batch``）
  对应关系的一次来源端游标变更：``upsert`` 建立或补正，``withdraw`` 撤回。
* ``PhysicalBatchView`` 是去重并按当时有效对应关系解析后的实物批次视图。
"""

from dataclasses import dataclass, field

from ..storage import Problem, as_object, key, many, whole

REGISTRATION_STREAM = 'batch_registrations'
MAPPING_STREAM = 'batch_mappings'
BATCH_RECEIPT_TABLE = 'batch_quote_receipts'

OP_UPSERT = 'upsert'
OP_WITHDRAW = 'withdraw'


def _evidence_refs(raw):
    supplied = raw.get('evidence')
    if supplied is None:
        return ()
    if not isinstance(supplied, (list, tuple)):
        raise Problem('invalid_list', 'evidence must be an array of evidence references')
    refs = []
    for offset, item in enumerate(supplied, 1):
        if isinstance(item, str):
            ref = item.strip()
        elif isinstance(item, dict):
            ref = str(item.get('ref') or item.get('id') or item.get('evidence_id') or item.get('kind') or '').strip()
            kind = item.get('kind')
            if kind and ref and ':' not in ref:
                ref = f'{key(kind, "evidence kind", 40)}:{ref}'
        else:
            raise Problem('invalid_evidence', f'evidence row {offset} must be a string or object')
        if not ref or len(ref) > 200:
            raise Problem('invalid_evidence', f'evidence row {offset} has an empty or oversized reference')
        refs.append(ref)
    return tuple(dict.fromkeys(refs))


@dataclass(frozen=True)
class BatchRegistration:
    registration_id: str
    point: str
    batch_code: str
    quantity: int
    verified_quantity: int
    physical_batch: str | None = None
    nursery: str | None = None
    evidence_complete: bool = False
    evidence: tuple[str, ...] = ()
    sequence: int = 0
    received: int = 0
    sampled: int = 0

    @classmethod
    def read(cls, raw):
        row = as_object(raw, 'batch registration')
        registration_id = key(row.get('registration_id') or row.get('record_id'), 'registration_id')
        point = key(row.get('point') or row.get('source') or row.get('register_point'), 'point')
        batch_code = key(row.get('batch_code') or row.get('batch_no') or row.get('code'), 'batch_code')
        quantity = whole(row.get('quantity') or row.get('plants') or row.get('amount'), 'quantity', 1, 10_000_000)
        evidence = _evidence_refs(row)
        complete = bool(row.get('evidence_complete', row.get('evidence_ready', False)))
        if 'verified_quantity' in row and row['verified_quantity'] is not None:
            verified = whole(row['verified_quantity'], 'verified_quantity', 0, quantity)
        elif 'verified' in row and row['verified'] is not None:
            verified = whole(row['verified'], 'verified_quantity', 0, quantity)
        else:
            # 没有给出证据覆盖量时，只有明确声明证据齐套才把整批视为已证实；
            # 否则整批进入存疑口径，交由配苗裁决给保守可报量。
            verified = quantity if complete else 0
        physical = row.get('physical_batch') or row.get('batch_id') or row.get('physical_batch_id')
        physical_batch = key(physical, 'physical_batch') if physical else None
        nursery_raw = row.get('nursery') or row.get('nursery_lot') or row.get('identifier')
        nursery = key(nursery_raw, 'nursery') if nursery_raw else None
        sequence = whole(row.get('sequence', 0), 'sequence', 0)
        received = whole(row.get('received') or row.get('received_at', 0), 'received')
        sampled = whole(row.get('sampled') or row.get('sampled_at', 0), 'sampled')
        if received and sampled and received < sampled:
            raise Problem('registration_clock_order', 'received before sampled')
        return cls(registration_id, point, batch_code, quantity, verified, physical_batch, nursery,
                   complete, evidence, sequence, received, sampled)

    def payload(self):
        return {
            'registration_id': self.registration_id, 'point': self.point, 'batch_code': self.batch_code,
            'quantity': self.quantity, 'verified_quantity': self.verified_quantity,
            'physical_batch': self.physical_batch, 'nursery': self.nursery,
            'evidence_complete': self.evidence_complete, 'evidence': list(self.evidence),
            'sequence': self.sequence, 'received': self.received, 'sampled': self.sampled,
        }


@dataclass(frozen=True)
class MappingChange:
    row: int
    batch_code: str
    operation: str
    sequence: int
    physical_batch: str | None
    reason: str | None

    @classmethod
    def read(cls, raw, row):
        item = as_object(raw, 'batch mapping change')
        operation = key(item.get('operation'), 'operation', 20)
        if operation not in (OP_UPSERT, OP_WITHDRAW):
            raise Problem('bad_operation', 'mapping changes use upsert or withdraw')
        batch_code = key(item.get('batch_code') or item.get('batch_no') or item.get('code'), 'batch_code')
        sequence = whole(item.get('sequence'), 'sequence', 1)
        physical_raw = item.get('physical_batch') or item.get('batch_id') or item.get('physical_batch_id')
        physical_batch = key(physical_raw, 'physical_batch') if physical_raw else None
        if operation == OP_UPSERT and not physical_batch:
            raise Problem('mapping_target_missing', 'upsert mapping must name the physical batch')
        reason_raw = item.get('reason')
        reason = key(reason_raw, 'reason', 200) if reason_raw else None
        return cls(row, batch_code, operation, sequence, physical_batch, reason)


@dataclass(frozen=True)
class PhysicalBatchView:
    batch_id: str
    nursery: str | None
    codes: tuple[str, ...]
    points: tuple[str, ...]
    registration_ids: tuple[str, ...]
    quantity: int
    verified_quantity: int
    doubtful_quantity: int
    evidence: tuple[str, ...]
    evidence_complete: bool
    sequence: int
    last_received: int
    report_count: int
    duplicate_reports: int
    quarantined: bool = False

    def as_brief(self):
        return {
            'batch_id': self.batch_id, 'nursery': self.nursery, 'batch_codes': list(self.codes),
            'points': list(self.points), 'registration_ids': list(self.registration_ids),
            'physical_quantity': self.quantity, 'verified_quantity': self.verified_quantity,
            'doubtful_quantity': self.doubtful_quantity, 'evidence': list(self.evidence),
            'evidence_complete': self.evidence_complete, 'report_count': self.report_count,
            'duplicate_reports': self.duplicate_reports, 'quarantined': self.quarantined,
        }


@dataclass(frozen=True)
class BatchQuoteRequest:
    request_id: str
    subject: str
    text: str
    at: int
    amount: int
    limit: int
    actor: str
    district: str | None = None
    category: str | None = None
    units: float | None = None
    batch_id: str | None = None
    batch_code: str | None = None

    @classmethod
    def read(cls, raw, actor, now, settings):
        form = as_object(raw, 'batch inquiry')
        allowed = {'request_id', 'subject', 'text', 'at', 'amount', 'limit', 'district', 'category',
                   'units', 'batch_id', 'batch_code', 'from_request'}
        unknown = sorted(set(form) - allowed)
        if unknown:
            raise Problem('unrecognized_batch_query_field', ', '.join(unknown))
        request_id = key(form.get('request_id'), 'request_id')
        subject = key(form.get('subject') or request_id, 'subject')
        text_raw = form.get('text')
        text = key(text_raw, 'text', 420) if text_raw else ''
        at = whole(form['at'], 'at', high=now) if 'at' in form else now
        amount = whole(form.get('amount', 1), 'amount', 1, settings.get('max_request', 250))
        limit = whole(form.get('limit', 4), 'limit', 1, settings.get('display_limit', 8))
        district = key(form['district'], 'district') if form.get('district') else None
        category = key(form['category'], 'category') if form.get('category') else None
        units = float(form['units']) if isinstance(form.get('units'), (int, float)) else None
        batch_id = key(form['batch_id'], 'batch_id') if form.get('batch_id') else None
        batch_code = key(form['batch_code'], 'batch_code') if form.get('batch_code') else None
        return cls(request_id, subject, text, at, amount, limit, key(actor, 'actor'),
                   district, category, units, batch_id, batch_code)

    def digest_dict(self):
        # 省略的 at 不进重试签名，与主询单回执口径一致。
        return {name: value for name, value in (
            ('request_id', self.request_id), ('subject', self.subject), ('text', self.text),
            ('amount', self.amount), ('limit', self.limit), ('district', self.district),
            ('category', self.category), ('units', self.units), ('batch_id', self.batch_id),
            ('batch_code', self.batch_code)) if value is not None}
