"""补登记录的并发安全存储与“同一实物批次只算一份”的聚合。

登记记录落在独立的 SQLite 表上，``registration_id`` 是重试幂等键；
不同登记点的不同记录可以指向同一实物批次，聚合时按解析出的
``physical_batch`` 分组合并，库存取该批次的权威一份，绝不按补登条数累加。
"""

import json

from ..storage import encoded
from .contracts import BatchRegistration, PhysicalBatchView

REGISTRATION_TABLE = 'batch_registration'


def ensure_schema(tx):
    # 表通常由 NurseryLedger 的主 SCHEMA 建立；这里按单条语句幂等补建，
    # 不使用 executescript，以免在已开启的写事务里触发隐式提交。
    tx.sql.execute(f'''CREATE TABLE IF NOT EXISTS {REGISTRATION_TABLE} (
        registration_id TEXT PRIMARY KEY, point TEXT NOT NULL, batch_code TEXT NOT NULL,
        quantity INTEGER NOT NULL, verified_quantity INTEGER NOT NULL, physical_batch TEXT,
        nursery TEXT, evidence_complete INTEGER NOT NULL, evidence TEXT NOT NULL,
        sequence INTEGER NOT NULL, received INTEGER NOT NULL, sampled INTEGER NOT NULL,
        payload TEXT NOT NULL)''')
    tx.sql.execute(f'CREATE INDEX IF NOT EXISTS batch_registration_code ON {REGISTRATION_TABLE}(batch_code)')
    tx.sql.execute(f'CREATE INDEX IF NOT EXISTS batch_registration_physical ON {REGISTRATION_TABLE}(physical_batch)')


def store_registrations(tx, records):
    """写入已解析记录；同号同内容幂等，同号异内容判冲突。

    返回 ``(inserted, duplicates, conflicts)``，conflicts 为
    ``(row, registration_id)`` 列表，由调用方转成拒绝行。
    """
    ensure_schema(tx)
    inserted = 0
    duplicates = 0
    conflicts = []
    for row, record in records:
        existing = tx.sql.execute(
            f'SELECT payload FROM {REGISTRATION_TABLE} WHERE registration_id=?',
            (record.registration_id,)).fetchone()
        payload = encoded(record.payload())
        if existing is not None:
            if existing['payload'] == payload:
                duplicates += 1
            else:
                conflicts.append((row, record.registration_id))
            continue
        tx.sql.execute(
            f'''INSERT INTO {REGISTRATION_TABLE}(registration_id, point, batch_code, quantity,
                verified_quantity, physical_batch, nursery, evidence_complete, evidence, sequence,
                received, sampled, payload) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)''',
            (record.registration_id, record.point, record.batch_code, record.quantity,
             record.verified_quantity, record.physical_batch, record.nursery,
             1 if record.evidence_complete else 0, encoded(list(record.evidence)), record.sequence,
             record.received, record.sampled, payload))
        inserted += 1
    total = tx.sql.execute(f'SELECT COUNT(*) AS n FROM {REGISTRATION_TABLE}').fetchone()['n']
    return inserted, duplicates, conflicts, total


def load_registrations(tx, at=None):
    ensure_schema(tx)
    if at is None:
        rows = tx.sql.execute(f'SELECT payload FROM {REGISTRATION_TABLE} ORDER BY registration_id').fetchall()
    else:
        # 采样/到达双时刻口径：到达晚于查询时刻的补登不进入当时决策。
        rows = tx.sql.execute(
            f'SELECT payload FROM {REGISTRATION_TABLE} WHERE received=0 OR received<=? ORDER BY registration_id',
            (at,)).fetchall()
    return tuple(BatchRegistration(**json.loads(row['payload'])) for row in rows)


def active_code_mapping(mapping_state):
    """{批号: 实物批次}，已撤回的对应关系不在内。"""
    return {code: state['physical_batch'] for code, state in (mapping_state or {}).items()
            if not state.get('withdrawn') and state.get('physical_batch')}


def _catalog_facts(tx, at):
    """读取当时目录条目的地区/类别/检疫标记，缺失目录时返回空映射（独立可用）。"""
    edition = tx.edition('catalog', at=at)
    facts = {}
    for identifier, envelope in (edition.value or {}).items():
        entry = (envelope or {}).get('entry') or {}
        flags = set(entry.get('flags') or ())
        facts[identifier] = {
            'district': entry.get('district'), 'category': entry.get('category'),
            'quarantined': 'quarantine' in flags,
        }
    return facts, edition.marker


def aggregate_batches(tx, at, mapping_state=None, filters=None):
    """把补登记录解析并去重为实物批次视图。

    ``filters`` 可含 ``district`` / ``category`` / ``batch_id`` / ``batch_code``，
    过滤发生在批次聚合之后；检疫未通过的关联苗圃批次标记 ``quarantined``。
    返回 ``(batches, diagnostics)``。
    """
    filters = filters or {}
    if mapping_state is None:
        mapping_edition = tx.edition('batch_mappings', at=at)
        mapping_state = mapping_edition.value or {}
    mappings = active_code_mapping(mapping_state)
    catalog_facts, catalog_marker = _catalog_facts(tx, at)
    records = load_registrations(tx, at)

    groups = {}
    unresolved = []
    for record in records:
        batch_id = record.physical_batch or mappings.get(record.batch_code)
        if not batch_id:
            unresolved.append({'registration_id': record.registration_id, 'batch_code': record.batch_code,
                               'reason': 'mapping_withdrawn_or_missing'})
            continue
        groups.setdefault(batch_id, []).append(record)

    batches = []
    for batch_id in sorted(groups):
        reports = groups[batch_id]
        # 权威一份：来源游标最新、到达最晚、标识稳定的那条补登代表该实物批次的库存。
        canonical = max(reports, key=lambda r: (r.sequence, r.received, r.registration_id))
        codes = tuple(sorted({r.batch_code for r in reports} |
                             {code for code, target in mappings.items() if target == batch_id}))
        points = tuple(sorted({r.point for r in reports}))
        ids = tuple(r.registration_id for r in sorted(reports, key=lambda r: r.registration_id))
        evidence = tuple(dict.fromkeys(ref for r in reports for ref in r.evidence))
        quantity = canonical.quantity
        verified = min(canonical.verified_quantity, quantity)
        nursery = canonical.nursery or next((r.nursery for r in reports if r.nursery), None)
        facts = catalog_facts.get(nursery) if nursery else None
        quarantined = bool(facts and facts['quarantined'])
        view = PhysicalBatchView(
            batch_id=batch_id, nursery=nursery, codes=codes, points=points, registration_ids=ids,
            quantity=quantity, verified_quantity=verified, doubtful_quantity=quantity - verified,
            evidence=evidence, evidence_complete=canonical.evidence_complete or verified >= quantity,
            sequence=max(r.sequence for r in reports), last_received=max(r.received for r in reports),
            report_count=len(reports), duplicate_reports=len(reports) - 1, quarantined=quarantined)
        batches.append(view)

    excluded = []
    if filters.get('batch_id'):
        wanted = set(filters['batch_id'])
        batches = [b for b in batches if b.batch_id in wanted]
    if filters.get('batch_code'):
        wanted = set(filters['batch_code'])
        batches = [b for b in batches if wanted.intersection(b.codes)]
    if filters.get('district') or filters.get('category'):
        kept = []
        for batch in batches:
            facts = catalog_facts.get(batch.nursery) if batch.nursery else None
            if facts is None:
                # 没有目录可核对的独立批次不被地区/类别过滤误杀。
                kept.append(batch)
                continue
            if filters.get('district') and facts['district'] != filters['district']:
                continue
            if filters.get('category') and facts['category'] != filters['category']:
                continue
            kept.append(batch)
        batches = kept
    for batch in batches:
        if batch.quarantined:
            excluded.append({'batch_id': batch.batch_id, 'reason': 'nursery_batch_quarantined'})
    quotable = tuple(b for b in batches if not b.quarantined)
    diagnostics = {
        'unresolved_registrations': unresolved,
        'excluded_quarantine': excluded,
        'catalog_binding': catalog_marker,
        'mapping_codes_active': sorted(mappings),
    }
    return quotable, diagnostics


# 命名别名：把补登记录解析并去重为实物批次视图。
resolve_physical_batches = aggregate_batches
dedupe_batch_registrations = aggregate_batches
