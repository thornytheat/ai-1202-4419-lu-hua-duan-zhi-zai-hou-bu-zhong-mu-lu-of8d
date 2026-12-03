"""M8 实物批次台账、批号对应关系与证据分层配苗报价的回归测试。

覆盖任务叙述中的五条不变量：
1. 不同登记点并发补登同一实物批次，报价只算一份库存；
2. 补正批号对应关系后新报价按补正结果计算；
3. 旧报价仍可查到签发时冻结的批次依据；
4. 撤回对应关系后，晚到的旧记录不能让关系重新生效；
5. 证据没齐的存疑苗量由配苗检索（coverage_planning）决定保守可报量。
"""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from nurseryrepair.storage import NurseryLedger, Problem
from nurseryrepair.fixtures import load_settings
from nurseryrepair.batch_registry import BatchRegistry, consolidate_mappings
from nurseryrepair.batch_registry.contracts import MappingChange
from nurseryrepair.coverage_planning.batch_allocation import (
    BatchSupply, decide_batch_offers, classify_evidence)

T = 1780001200


class BatchTestCase(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.ledger = NurseryLedger(Path(self.temp.name) / 'batch.sqlite3')
        self.settings = load_settings()
        self.registry = BatchRegistry(self.settings)

    def manage(self, action, doc):
        with self.ledger.transaction(writing=True) as tx:
            endpoint = self.registry.register if action == 'registrations' else self.registry.apply_mappings
            return endpoint(tx, doc)

    def register(self, rows):
        return self.manage('registrations', {'rows': rows})

    def mappings(self, changes, **extra):
        doc = {'effective_at': T - 1000, 'changes': changes}
        doc.update(extra)
        return self.manage('mappings', doc)

    def quote(self, request_id='q1', at=T, amount=100, limit=8, **extra):
        doc = {'request_id': request_id, 'subject': 'case', 'at': at, 'amount': amount, 'limit': limit}
        doc.update(extra)
        return self.registry.quote(self.ledger, doc, 'reader', clock=lambda: at)

    def batches_at(self, at=T):
        with self.ledger.transaction() as tx:
            from nurseryrepair.batch_registry.inventory import aggregate_batches
            return aggregate_batches(tx, at)


class TestConcurrentRegistrationDedup(BatchTestCase):
    def test_concurrent_points_register_same_physical_batch_once(self):
        # 两个登记点用不同 registration_id 并发补登同一实物批次（显式实物标识，
        # 不依赖批号映射），每个线程独立写事务。
        def one(suffix, point):
            doc = {'rows': [{
                'registration_id': f'concurrent-{suffix}', 'point': point, 'batch_code': 'PC-DUP',
                'physical_batch': 'PB-DUP', 'quantity': 40, 'verified_quantity': 40,
                'evidence_complete': True, 'sequence': 1, 'received': T - 300}]}
            with self.ledger.transaction(writing=True) as tx:
                return self.registry.register(tx, doc)

        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(lambda args: one(*args),
                                    [('a', '登记点1'), ('b', '登记点2'), ('c', '登记点3'), ('d', '登记点4')]))
        self.assertTrue(all(result['rejected'] == [] for result in results))
        self.assertEqual(sum(result['inserted'] for result in results), 4)

        batches, diag = self.batches_at()
        batch = next(item for item in batches if item.batch_id == 'PB-DUP')
        # 四份补登是同一批苗的重复 sighting：库存只有一份 40，不是 160。
        self.assertEqual(batch.quantity, 40)
        self.assertEqual(batch.report_count, 4)
        self.assertEqual(batch.duplicate_reports, 3)
        self.assertEqual(len(batch.points), 4)
        self.assertEqual(diag['unresolved_registrations'], [])

        quote = self.quote(request_id='dup-quote', amount=100)
        line = next(item for item in quote['batch_sources'] if item['batch_id'] == 'PB-DUP')
        self.assertEqual(line['quantity'], 40)
        self.assertLessEqual(line['quantity'], line['quotable_cap'])
        self.assertLessEqual(quote['total_quoted'], 100)

    def test_same_registration_id_replay_is_idempotent(self):
        row = {'registration_id': 'same-id', 'point': '登记点1', 'batch_code': 'PC-X',
               'physical_batch': 'PB-X', 'quantity': 10, 'verified_quantity': 10}
        first = self.register([row])
        second = self.register([dict(row)])
        self.assertEqual(first['inserted'], 1)
        self.assertEqual(second['inserted'], 0)
        self.assertEqual(second['duplicates'], 1)
        self.assertEqual(second['rejected'], [])
        with self.ledger.transaction() as tx:
            self.assertEqual(tx.sql.execute('SELECT COUNT(*) FROM batch_registration').fetchone()[0], 1)

    def test_same_registration_id_with_different_payload_conflicts(self):
        self.register([{'registration_id': 'rid', 'point': '登记点1', 'batch_code': 'PC-X',
                        'physical_batch': 'PB-X', 'quantity': 10}])
        result = self.register([{'registration_id': 'rid', 'point': '登记点1', 'batch_code': 'PC-X',
                                 'physical_batch': 'PB-X', 'quantity': 12}])
        self.assertIn('conflicting_registration', [item['reason'] for item in result['rejected']])
        batches, _ = self.batches_at()
        self.assertEqual(next(b for b in batches if b.batch_id == 'PB-X').quantity, 10)

    def test_bad_rows_are_isolated_but_good_rows_store(self):
        result = self.register([
            {'registration_id': 'good', 'point': '登记点1', 'batch_code': 'PC-G',
             'physical_batch': 'PB-G', 'quantity': 5, 'verified_quantity': 5},
            {'registration_id': 'bad-qty', 'point': '登记点1', 'batch_code': 'PC-G',
             'physical_batch': 'PB-G', 'quantity': 0},
            {'registration_id': 'bad-code', 'point': '登记点1', 'quantity': 5},
        ])
        reasons = [item['reason'] for item in result['rejected']]
        self.assertIn('invalid_integer', reasons)
        self.assertIn('invalid_text', reasons)
        self.assertEqual(result['accepted'], 1)
        self.assertEqual(result['stored'], 1)


class TestMappingCorrectionAndReceiptBasis(BatchTestCase):
    def seed_lifecycle(self):
        self.register([
            {'registration_id': 'r-c', 'point': '登记点1', 'batch_code': 'PC-C', 'quantity': 24,
             'verified_quantity': 24, 'evidence_complete': True, 'received': T - 500},
            {'registration_id': 'r-d', 'point': '登记点4', 'batch_code': 'PC-D', 'quantity': 28,
             'verified_quantity': 28, 'evidence_complete': True, 'received': T - 400},
        ])
        self.mappings([
            {'operation': 'upsert', 'sequence': 1, 'batch_code': 'PC-C', 'physical_batch': 'PB-C-OLD'},
            {'operation': 'upsert', 'sequence': 1, 'batch_code': 'PC-D', 'physical_batch': 'PB-D'},
        ], effective_at=T - 1000)
        old = self.quote('q-old', at=T - 200, amount=100)
        self.mappings([
            {'operation': 'upsert', 'sequence': 2, 'batch_code': 'PC-C', 'physical_batch': 'PB-C-NEW',
             'reason': '补正批号对应关系'}], expected_generation=1, effective_at=T - 100)
        new = self.quote('q-new', at=T, amount=100)
        return old, new

    def test_correction_redirects_new_quote_but_old_receipt_freezes_basis(self):
        old, new = self.seed_lifecycle()
        self.assertEqual(old['basis']['mappings_as_of_issue']['PC-C']['physical_batch'], 'PB-C-OLD')
        self.assertIn('PB-C-OLD', [line['batch_id'] for line in old['batch_sources']])
        self.assertEqual(new['basis']['mappings_as_of_issue']['PC-C']['physical_batch'], 'PB-C-NEW')
        new_ids = [line['batch_id'] for line in new['batch_sources']]
        self.assertIn('PB-C-NEW', new_ids)
        self.assertNotIn('PB-C-OLD', new_ids)
        # 旧报价在补正之后仍可回读，内容与签发时完全一致。
        reread = self.registry.read_receipt(self.ledger, 'reader', 'q-old')
        self.assertEqual(reread, old)
        self.assertEqual(reread['basis']['mappings_as_of_issue']['PC-C']['physical_batch'], 'PB-C-OLD')
        self.assertEqual([line['batch_id'] for line in reread['batch_sources']],
                         [line['batch_id'] for line in old['batch_sources']])

    def test_retry_same_request_returns_single_receipt_and_conflict_on_params(self):
        self.register([{'registration_id': 'r-a', 'point': '登记点1', 'batch_code': 'PC-A',
                        'physical_batch': 'PB-A', 'quantity': 10, 'verified_quantity': 10}])
        first = self.quote('q-retry', amount=10)
        second = self.quote('q-retry', amount=10)
        self.assertEqual(first, second)
        with self.ledger.transaction() as tx:
            self.assertEqual(tx.sql.execute('SELECT COUNT(*) FROM batch_quote_receipts').fetchone()[0], 1)
        with self.assertRaises(Problem) as error:
            self.quote('q-retry', amount=9)
        self.assertEqual(error.exception.code, 'request_conflict')

    def test_receipt_missing_is_typed_404(self):
        with self.assertRaises(Problem) as error:
            self.registry.read_receipt(self.ledger, 'reader', 'never-issued')
        self.assertEqual(error.exception.code, 'batch_receipt_missing')
        self.assertEqual(error.exception.status, 404)

    def test_concurrent_identical_batch_quotes_write_one_receipt(self):
        self.register([{'registration_id': 'r-a', 'point': '登记点1', 'batch_code': 'PC-A',
                        'physical_batch': 'PB-A', 'quantity': 10, 'verified_quantity': 10}])
        doc = {'request_id': 'concurrent-quote', 'subject': 'case', 'at': T, 'amount': 10, 'limit': 8}

        def ask(_):
            return self.registry.quote(self.ledger, dict(doc), 'reader', clock=lambda: T)

        with ThreadPoolExecutor(max_workers=4) as pool:
            replies = list(pool.map(ask, range(4)))
        self.assertTrue(all(reply == replies[0] for reply in replies))
        with self.ledger.transaction() as tx:
            self.assertEqual(tx.sql.execute('SELECT COUNT(*) FROM batch_quote_receipts').fetchone()[0], 1)

    def test_mapping_windows_are_half_open_by_effective_time(self):
        self.register([{'registration_id': 'r-t', 'point': '登记点1', 'batch_code': 'PC-T',
                        'quantity': 8, 'verified_quantity': 8, 'evidence_complete': True}])
        self.mappings([{'operation': 'upsert', 'sequence': 1, 'batch_code': 'PC-T',
                         'physical_batch': 'PB-T'}], effective_at=T)
        before = self.quote('q-before', at=T - 1, amount=8)
        self.assertEqual(before['batch_sources'], [])
        self.assertTrue(before['rejected_or_unresolved']['unresolved_registrations'])
        at_edge = self.quote('q-edge', at=T, amount=8)
        self.assertEqual([line['batch_id'] for line in at_edge['batch_sources']], ['PB-T'])


class TestWithdrawalAndLateRecords(BatchTestCase):
    def test_withdrawn_mapping_tombstone_blocks_late_legacy_record(self):
        self.register([
            {'registration_id': 'r-d1', 'point': '登记点4', 'batch_code': 'PC-D', 'quantity': 28,
             'verified_quantity': 28, 'evidence_complete': True, 'received': T - 400},
            {'registration_id': 'r-d-late', 'point': '登记点9', 'batch_code': 'PC-D', 'quantity': 28,
             'verified_quantity': 28, 'evidence_complete': True, 'received': T + 300},
        ])
        self.mappings([{'operation': 'upsert', 'sequence': 1, 'batch_code': 'PC-D',
                        'physical_batch': 'PB-D'}], effective_at=T - 1000)
        self.mappings([{'operation': 'withdraw', 'sequence': 2, 'batch_code': 'PC-D',
                        'reason': '苗圃撤回'}], expected_generation=1, effective_at=T + 100)
        # 撤回之后才到的旧序号（seq=1）对应记录，必须被游标规则拒绝。
        late = self.mappings([{'operation': 'upsert', 'sequence': 1, 'batch_code': 'PC-D',
                               'physical_batch': 'PB-D', 'reason': '晚到旧记录'}],
                             expected_generation=2, effective_at=T + 200)
        self.assertEqual([item['reason'] for item in late['rejected']], ['stale_row_sequence'])
        with self.ledger.transaction() as tx:
            state = tx.edition('batch_mappings').value['PC-D']
        self.assertTrue(state['withdrawn'])
        self.assertEqual(state['sequence'], 2)
        self.assertEqual(state['operation'], 'withdraw')
        # 晚到的补登本身作为事实留存，但无法经已撤回的关系解析回 PB-D。
        after = self.quote('q-after', at=T + 400, amount=100)
        self.assertNotIn('PB-D', [line['batch_id'] for line in after['batch_sources']])
        unresolved = {item['registration_id'] for item in after['rejected_or_unresolved']['unresolved_registrations']}
        self.assertEqual(unresolved, {'r-d1', 'r-d-late'})

    def test_consolidate_same_sequence_replay_is_idempotent_conflict_differs(self):
        previous = {'PC-D': {'sequence': 2, 'physical_batch': 'PB-D', 'withdrawn': True,
                             'operation': 'withdraw', 'effective_at': 1, 'reason': None}}
        merged, applied, rejected, replayed = consolidate_mappings(
            previous, [{'operation': 'withdraw', 'sequence': 2, 'batch_code': 'PC-D'}], 1)
        self.assertEqual(rejected, [])
        self.assertEqual(replayed, 1)
        self.assertEqual(merged['PC-D']['sequence'], 2)
        # 同序号但指向不同实物批次 = 同游标冲突，不能静默覆盖墓碑。
        _, _, rejected_conflict, _ = consolidate_mappings(
            previous, [{'operation': 'upsert', 'sequence': 2, 'batch_code': 'PC-D',
                        'physical_batch': 'PB-D-NEW'}], 2)
        self.assertEqual([item['reason'] for item in rejected_conflict], ['stale_row_sequence'])

    def test_conflicting_same_sequence_rows_are_isolated(self):
        merged, applied, rejected, _ = consolidate_mappings(
            {}, [
                {'operation': 'upsert', 'sequence': 2, 'batch_code': 'PC-X', 'physical_batch': 'PB-1'},
                {'operation': 'upsert', 'sequence': 2, 'batch_code': 'PC-X', 'physical_batch': 'PB-2'},
            ], 1)
        self.assertEqual(applied, [])
        self.assertEqual({item['reason'] for item in rejected}, {'conflicting_mapping'})
        self.assertNotIn('PC-X', merged)


class TestEvidenceAllocationDecision(unittest.TestCase):
    def settings(self, **over):
        settings = dict(load_settings())
        settings.update(over)
        return settings

    def offer(self, batches, amount=100, limit=8, **settings):
        return decide_batch_offers(tuple(batches), amount, limit, self.settings(**settings))

    def test_complete_batch_is_quoted_in_full(self):
        decision = self.offer([BatchSupply('B1', 100, 100, 0, points=1)])
        self.assertEqual(decision.status, 'batch_quote_covered')
        self.assertEqual(decision.lines[0].quantity, 100)
        self.assertEqual(decision.lines[0].certain, 100)
        self.assertEqual(decision.lines[0].doubtful, 0)

    def test_partial_evidence_planner_sets_conservative_doubtful_quota(self):
        # 60 株证据齐全，40 株存疑；系数 0.5 → 存疑最多报 20，批次上限 80。
        decision = self.offer([BatchSupply('B1', 100, 60, 40, points=1)], amount=100)
        line = decision.lines[0]
        self.assertEqual(line.cap, 80)
        self.assertEqual(line.quantity, 80)
        self.assertEqual((line.certain, line.doubtful), (60, 20))
        risk = decision.evidence_decisions[0]
        self.assertEqual(risk['doubtful_quotable'], 20)
        self.assertEqual(risk['doubtful_withheld'], 20)
        self.assertEqual(decision.status, 'partial_batch_supply')
        self.assertEqual(decision.open_quantity, 20)

    def test_missing_evidence_still_gets_a_nonzero_conservative_offer(self):
        # 证据完全没齐：全扣会耽误补种；配苗裁决给 50% 保守额度而非 0 或全量。
        decision = self.offer([BatchSupply('B1', 50, 0, 50, points=1)], amount=50)
        self.assertEqual(len(decision.lines), 1)
        self.assertEqual(decision.lines[0].quantity, 25)
        self.assertEqual(decision.lines[0].doubtful, 25)
        self.assertEqual(decision.evidence_decisions[0]['evidence_state'], 'missing')

    def test_corroborating_points_raise_factor_but_are_capped(self):
        single = self.offer([BatchSupply('B1', 100, 0, 100, points=1)])
        three = self.offer([BatchSupply('B1', 100, 0, 100, points=3)])
        many = self.offer([BatchSupply('B1', 100, 0, 100, points=20)])
        self.assertEqual(single.evidence_decisions[0]['doubtful_quotable'], 50)
        # 0.5 + 0.1*(3-1) = 0.7
        self.assertEqual(three.evidence_decisions[0]['doubtful_quotable'], 70)
        # 上限 0.9
        self.assertEqual(many.evidence_decisions[0]['doubtful_quotable'], 90)

    def test_allocation_respects_demand_limit_and_cap_and_is_deterministic(self):
        batches = [BatchSupply(f'B{i}', 60, 30, 30, points=1) for i in range(5)]
        first = self.offer(batches, amount=120, limit=3)
        reversed_decision = self.offer(list(reversed(batches)), amount=120, limit=3)
        self.assertEqual(first, reversed_decision)
        self.assertLessEqual(len(first.lines), 3)
        self.assertLessEqual(sum(line.quantity for line in first.lines), 120)
        for line in first.lines:
            self.assertLessEqual(line.quantity, line.cap)
            self.assertGreaterEqual(line.certain + line.doubtful, line.quantity - 0)
        self.assertEqual(len({line.batch_id for line in first.lines}), len(first.lines))

    def test_strong_evidence_batches_fill_first(self):
        risky = BatchSupply('risky', 100, 0, 100, points=1)   # cap 50
        solid = BatchSupply('solid', 40, 40, 0, points=1)   # cap 40
        decision = self.offer([risky, solid], amount=60)
        self.assertEqual([line.batch_id for line in decision.lines], ['solid', 'risky'])
        self.assertEqual((decision.lines[0].quantity, decision.lines[1].quantity), (40, 20))

    def test_empty_batches_have_typed_reason(self):
        decision = self.offer((), amount=10)
        self.assertEqual(decision.status, 'no_physical_batch')
        self.assertEqual(decision.reasons, {'no_physical_batch': 1})
        self.assertEqual(decision.lines, ())

    def test_classify_evidence_states(self):
        self.assertEqual(classify_evidence(10, 10), 'complete')
        self.assertEqual(classify_evidence(0, 10), 'missing')
        self.assertEqual(classify_evidence(4, 10), 'partial')


if __name__ == '__main__':
    unittest.main()
