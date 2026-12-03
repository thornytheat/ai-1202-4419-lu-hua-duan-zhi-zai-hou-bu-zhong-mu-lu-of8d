"""批次报价回执：签发即冻结当时的批次依据。

与主询单回执不同，批次报价的旧回执在批号对应关系补正或撤回后仍必须能
按签发时的批次依据回读，因此回执保存的是自包含快照，回读不再用现行版本
复核（现行关系变化只影响新报价）。同 ``(principal, request_id)`` 的相同
请求重试返回同一份回执。
"""

import json

from ..storage import Problem, encoded, fingerprint
from .contracts import BATCH_RECEIPT_TABLE

def ensure_receipt_table(tx):
    tx.sql.execute(f'''CREATE TABLE IF NOT EXISTS {BATCH_RECEIPT_TABLE} (
        principal TEXT NOT NULL,
        request_id TEXT NOT NULL,
        request_digest TEXT NOT NULL,
        result TEXT NOT NULL,
        issued INTEGER NOT NULL,
        PRIMARY KEY(principal, request_id))''')


def request_digest(request):
    return fingerprint(request.digest_dict())


def find_receipt(tx, principal, request_id):
    ensure_receipt_table(tx)
    row = tx.sql.execute(
        f'SELECT request_digest, result FROM {BATCH_RECEIPT_TABLE} WHERE principal=? AND request_id=?',
        (principal, request_id)).fetchone()
    if row is None:
        return None
    return row['request_digest'], json.loads(row['result'])


def save_receipt(tx, principal, request_id, digest, result, issued):
    ensure_receipt_table(tx)
    tx.sql.execute(
        f'INSERT INTO {BATCH_RECEIPT_TABLE}(principal, request_id, request_digest, result, issued) '
        'VALUES (?,?,?,?,?)',
        (principal, request_id, digest, encoded(result), issued))


def build_basis(request, mapping_marker, mapping_state, diagnostics, decision, settings):
    """冻结签发时所用的批号对应关系与批次身份，供旧报价回读审计。"""
    used_mappings = {
        code: {'physical_batch': state.get('physical_batch'), 'sequence': state.get('sequence'),
               'withdrawn': bool(state.get('withdrawn')), 'operation': state.get('operation'),
               'effective_at': state.get('effective_at')}
        for code, state in sorted((mapping_state or {}).items())
        if code in diagnostics.get('mapping_codes_active', []) or state.get('withdrawn')
    }
    return {
        'kind': 'batch_basis_snapshot',
        'mapping_stream': 'batch_mappings',
        'mapping_edition': mapping_marker,
        'mappings_as_of_issue': used_mappings,
        'active_mapping_codes': list(diagnostics.get('mapping_codes_active', [])),
        'catalog_edition': diagnostics.get('catalog_binding'),
        'allocation_rule': decision.details.get('allocation_rule'),
        'settings_fingerprint': fingerprint(settings or {}),
        'batch_identities': [
            {'batch_id': risk['batch_id'], 'nursery': risk['nursery'],
             'physical_quantity': risk['physical_quantity'], 'verified_quantity': risk['verified_quantity'],
             'doubtful_quantity': risk['doubtful_quantity']}
            for risk in decision.evidence_decisions],
    }


def assemble_receipt(request, decision, diagnostics, mapping_marker, mapping_state, settings, issued):
    basis = build_basis(request, mapping_marker, mapping_state, diagnostics, decision, settings)
    return {
        'kind': 'batch_quote',
        'request_id': request.request_id,
        'subject': request.subject,
        'actor': request.actor,
        'as_of': request.at,
        'issued_at': issued,
        'query': {'text': request.text, 'amount': request.amount, 'limit': request.limit,
                  'district': request.district, 'category': request.category, 'units': request.units,
                  'batch_id': request.batch_id, 'batch_code': request.batch_code},
        'outcome': decision.status,
        'batch_sources': [line.describe() for line in decision.lines],
        'total_quoted': decision.total_quoted,
        'open_quantity': decision.open_quantity,
        'evidence_decisions': list(decision.evidence_decisions),
        'details': decision.details,
        'rejected_or_unresolved': {
            'unresolved_registrations': diagnostics.get('unresolved_registrations', []),
            'excluded_quarantine': diagnostics.get('excluded_quarantine', []),
        },
        'basis': basis,
        'basis_policy': 'snapshot_at_issue',
    }


def require_receipt(tx, principal, request_id):
    stored = find_receipt(tx, principal, request_id)
    if stored is None:
        raise Problem('batch_receipt_missing', f'no batch quote receipt for {request_id}', 404)
    return stored[1]
