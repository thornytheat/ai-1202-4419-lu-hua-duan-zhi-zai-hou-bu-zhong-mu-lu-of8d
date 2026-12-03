"""``batch-demo`` 的值班走查：用一份样本数据演示五条业务不变量并自检。

脚本顺序刻意把“并发补登同一批”放在生命周期报价之后：前五步先验证
去重（PB-A 双点补登）、证据分层配苗、补正、旧回执冻结、撤回与晚到记录，
最后再用两个线程并发补登 PB-E 验证真实并发下库存仍只算一份。
"""

import json
from concurrent.futures import ThreadPoolExecutor

from ..storage import Problem
from .inventory import aggregate_batches


def load_batch_scenario():
    from ..fixtures import ROOT
    path = ROOT / 'sample_data' / 'batch_register.json'
    with path.open(encoding='utf-8') as handle:
        return json.load(handle)


def _check(checks, name, passed, detail):
    checks.append({'name': name, 'passed': bool(passed), 'detail': detail})
    return bool(passed)


def run_batch_walkthrough(desk, scenario=None):
    data = scenario or load_batch_scenario()
    checks = []
    report = {'documents': {}}
    step = [0]

    def manage(action, doc):
        step[0] += 1
        result = desk.manage(action, doc)
        report['documents'][f'{step[0]:02d}:{action}:{doc.get("request_id") or doc.get("effective_at")}'] = result
        return result

    # 1) 初始补登：PB-A 已含两个登记点对同一实物批次的重复补登。
    registration = manage('batch-registrations', data['registrations'])
    _check(checks, 'registration_rows_stored_without_rejection',
           registration['rejected'] == [] and registration['stored'] == 5, registration)

    mapping = manage('batch-mappings', data['mapping_initial'])
    _check(checks, 'initial_mapping_published', mapping['rejected'] == [] and mapping['codes'] == 5, mapping)

    # 2) 第一张批次报价（补正前）：PC-C 依据 PB-C-OLD；PB-B 证据不全由配苗裁决给保守量。
    old_quote = desk.batch_quote(data['quote_old'], 'reader')
    report['quote_before_correction'] = old_quote
    old_lines = {line['batch_id']: line for line in old_quote['batch_sources']}
    _check(checks, 'quote_is_grounded_on_physical_batches',
           set(old_lines) == {'PB-A', 'PB-B', 'PB-C-OLD', 'PB-D'}, sorted(old_lines))
    _check(checks, 'same_batch_registered_twice_counts_once',
           old_lines['PB-A']['quantity'] == 40, old_lines['PB-A'])
    pb_b_risk = next(risk for risk in old_quote['evidence_decisions'] if risk['batch_id'] == 'PB-B')
    _check(checks, 'planner_decides_doubtful_quota',
           pb_b_risk['doubtful_quantity'] == 12 and pb_b_risk['doubtful_quotable'] == 6
           and pb_b_risk['doubtful_withheld'] == 6 and pb_b_risk['doubtful_quote_factor'] == 0.5,
           pb_b_risk)
    pb_b_line = old_lines['PB-B']
    _check(checks, 'partial_evidence_quote_is_partial_not_all_or_nothing',
           pb_b_line['quantity'] == 23 and pb_b_line['certain_quantity'] == 20
           and pb_b_line['doubtful_quantity'] == 3
           and 0 < pb_b_line['doubtful_quantity'] <= pb_b_risk['doubtful_quotable'], pb_b_line)
    _check(checks, 'quote_never_exceeds_physical_stock',
           all(line['quantity'] <= line['quotable_cap'] for line in old_quote['batch_sources']),
           [(line['batch_id'], line['quantity'], line['quotable_cap']) for line in old_quote['batch_sources']])
    _check(checks, 'old_quote_basis_before_correction',
           old_quote['basis']['mappings_as_of_issue']['PC-C']['physical_batch'] == 'PB-C-OLD',
           old_quote['basis']['mappings_as_of_issue']['PC-C'])

    # 3) 补正批号对应关系：新报价按 PB-C-NEW 计算。
    correction = manage('batch-mappings', data['mapping_correction'])
    _check(checks, 'correction_applied_with_new_sequence',
           correction['rejected'] == [] and correction['edition']['generation'] == 2, correction)
    corrected = desk.batch_quote(data['quote_corrected'], 'reader')
    report['quote_after_correction'] = corrected
    corrected_ids = {line['batch_id'] for line in corrected['batch_sources']}
    _check(checks, 'new_quote_uses_corrected_mapping',
           'PB-C-NEW' in corrected_ids and 'PB-C-OLD' not in corrected_ids
           and corrected['basis']['mappings_as_of_issue']['PC-C']['physical_batch'] == 'PB-C-NEW',
           sorted(corrected_ids))

    # 4) 旧报价仍可回读，且保留签发时的批次依据。
    reread = desk.batch_receipt('reader', data['quote_old']['request_id'])
    report['old_receipt_reread'] = reread
    _check(checks, 'old_quote_keeps_issue_batch_basis',
           reread == old_quote
           and reread['basis']['mappings_as_of_issue']['PC-C']['physical_batch'] == 'PB-C-OLD'
           and 'PB-C-OLD' in {line['batch_id'] for line in reread['batch_sources']},
           {'basis': reread['basis']['mappings_as_of_issue']['PC-C'],
            'lines': [line['batch_id'] for line in reread['batch_sources']]})

    # 5) 撤回对应关系；撤回后晚到的旧序号记录不得复活关系。
    withdrawal = manage('batch-mappings', data['mapping_withdrawal'])
    _check(checks, 'withdrawal_published', withdrawal['rejected'] == [] and withdrawal['edition']['generation'] == 3,
           withdrawal)
    late_mapping = manage('batch-mappings', data['late_mapping'])
    _check(checks, 'late_legacy_mapping_rejected',
           [item['reason'] for item in late_mapping['rejected']] == ['stale_row_sequence'], late_mapping)
    late_registration = manage('batch-registrations', data['late_registration'])
    _check(checks, 'late_registration_stored_as_fact_but_does_not_touch_mapping',
           late_registration['rejected'] == [], late_registration)

    after = desk.batch_quote(data['quote_after_withdrawal'], 'reader')
    report['quote_after_withdrawal'] = after
    after_ids = {line['batch_id'] for line in after['batch_sources']}
    unresolved_ids = {item['registration_id'] for item in after['rejected_or_unresolved']['unresolved_registrations']}
    _check(checks, 'withdrawn_relation_not_resurrected_by_late_records',
           'PB-D' not in after_ids and {'batch-reg-d1', 'batch-reg-d-late'} <= unresolved_ids,
           {'lines': sorted(after_ids), 'unresolved': sorted(unresolved_ids)})
    with desk.ledger.transaction() as tx:
        state = tx.edition('batch_mappings').value['PC-D']
    _check(checks, 'mapping_tombstone_remains_withdrawn',
           state['withdrawn'] is True and state['sequence'] == 3 and state['operation'] == 'withdraw', state)

    # 6) 两个登记点并发补登同一批 PB-E：两个写都成功，聚合库存只算一份。
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(desk.manage, 'batch-registrations', data['concurrent_a']),
                   pool.submit(desk.manage, 'batch-registrations', data['concurrent_b'])]
        concurrent_writes = [future.result() for future in futures]
    report['concurrent_writes'] = concurrent_writes
    _check(checks, 'concurrent_registrations_both_accepted',
           all(item['rejected'] == [] for item in concurrent_writes), concurrent_writes)
    with desk.ledger.transaction() as tx:
        batches, _ = aggregate_batches(tx, data['at'] + 400)
    e_view = next(batch for batch in batches if batch.batch_id == 'PB-E')
    _check(checks, 'concurrent_same_batch_single_inventory',
           e_view.quantity == 36 and e_view.report_count == 2 and e_view.duplicate_reports == 1
           and set(e_view.points) == {'登记点1', '登记点2'}, e_view.as_brief())
    concurrent_quote = desk.batch_quote(data['quote_concurrent'], 'reader')
    report['quote_concurrent'] = concurrent_quote
    e_line = next(line for line in concurrent_quote['batch_sources'] if line['batch_id'] == 'PB-E')
    _check(checks, 'concurrent_quote_counts_batch_once', e_line['quantity'] == 36, e_line)

    # 7) 相同请求编号重试返回同一份回执；同号异参冲突。
    retry = desk.batch_quote(dict(data['quote_corrected']), 'reader')
    _check(checks, 'batch_quote_retry_returns_single_receipt', retry == corrected,
           {'request_id': retry['request_id']})
    try:
        desk.batch_quote(dict(data['quote_corrected'], amount=1), 'reader')
        _check(checks, 'same_request_id_different_params_conflict', False, 'no conflict')
    except Problem as error:
        _check(checks, 'same_request_id_different_params_conflict', error.code == 'request_conflict', error.code)

    failed = [check for check in checks if not check['passed']]
    report['checks'] = checks
    report['passed'] = len(checks) - len(failed)
    report['failed'] = len(failed)
    if failed:
        raise Problem('batch_walkthrough_check_failed', json.dumps(failed, ensure_ascii=False), 422)
    return report
