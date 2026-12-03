"""批次报价在 Desk / HTTP / CLI 入口上的端到端回归。"""

from contextlib import contextmanager
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Thread
import unittest
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from nurseryrepair.desk import NurseryDesk
from nurseryrepair.fixtures import load_settings
from nurseryrepair.server import Service

ROOT = Path(__file__).resolve().parents[1]


@contextmanager
def running(desk):
    with Service(('127.0.0.1', 0), desk, 'terminal-operator', {'staff': 'staff-roster-demo'}) as service:
        thread = Thread(target=service.serve_forever, args=(0.01,), daemon=True)
        thread.start()
        try:
            yield 'http://127.0.0.1:' + str(service.server_port)
        finally:
            service.shutdown()
            thread.join(timeout=2)


def ask(site, route, body=None, token=None, method=None):
    headers = {'Content-Type': 'application/json'}
    if token is not None:
        headers['Authorization'] = 'Bearer ' + token
    data = json.dumps(body).encode() if body is not None else None
    request = Request(site + route, data=data, headers=headers, method=method)
    try:
        with urlopen(request, timeout=5) as result:
            return result.status, json.load(result)
    except HTTPError as error:
        with error:
            return error.code, json.load(error)


class TestBatchEntry(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.now = 1780001600
        self.clock_value = self.now
        self.desk = NurseryDesk(Path(self.temp.name) / 'batch-entry.sqlite3', load_settings(),
                                lambda: self.clock_value)
        self.desk.manage('batch-registrations', {'rows': [
            {'registration_id': 'e1', 'point': '登记点1', 'batch_code': 'PC-A', 'quantity': 40,
             'verified_quantity': 40, 'evidence_complete': True, 'received': self.now - 700},
            {'registration_id': 'e2', 'point': '登记点2', 'batch_code': 'PC-A', 'quantity': 40,
             'verified_quantity': 40, 'evidence_complete': True, 'received': self.now - 690},
            {'registration_id': 'e3', 'point': '登记点3', 'batch_code': 'PC-B', 'quantity': 32,
             'verified_quantity': 20, 'evidence': ['EV-1'], 'received': self.now - 600},
        ]})
        self.desk.manage('batch-mappings', {'effective_at': self.now - 1000, 'changes': [
            {'operation': 'upsert', 'sequence': 1, 'batch_code': 'PC-A', 'physical_batch': 'PB-A'},
            {'operation': 'upsert', 'sequence': 1, 'batch_code': 'PC-B', 'physical_batch': 'PB-B'},
        ]})
        self.inquiry = {'request_id': 'http-batch-1', 'subject': 'entry', 'text': '补植行道树',
                        'at': self.now, 'amount': 63, 'limit': 8}

    def test_desk_quote_dedup_and_evidence_decision(self):
        quote = self.desk.batch_quote(self.inquiry, 'reader')
        self.assertEqual(quote['outcome'], 'batch_quote_covered')
        by_id = {line['batch_id']: line for line in quote['batch_sources']}
        self.assertEqual(by_id['PB-A']['quantity'], 40)  # 两个登记点同一批只算一份
        self.assertEqual(by_id['PB-B']['quantity'], 23)  # 20 证实 + 3 保守存疑
        self.assertEqual(by_id['PB-B']['doubtful_quantity'], 3)
        # 回读返回同一份冻结回执。
        reread = self.desk.batch_receipt('reader', 'http-batch-1')
        self.assertEqual(reread, quote)
        with self.assertRaises(Exception):
            self.desk.batch_receipt('other-reader', 'http-batch-1')

    def test_http_batch_quote_receipt_and_admin_routes(self):
        with running(self.desk) as site:
            status, routes = ask(site, '/routes')
            self.assertEqual(status, 200)
            self.assertIn('POST /api/nursery/batch-quote', routes['routes'])
            self.assertIn('GET /api/nursery/batch-receipt?request_id=…', routes['routes'])
            self.assertIn('POST /api/admin/batch-registrations', routes['routes'])
            self.assertIn('POST /api/admin/batch-mappings', routes['routes'])

            # 管理写接口需要操作员密钥。
            self.assertEqual(ask(site, '/api/admin/batch-mappings',
                                 {'effective_at': self.now + 10, 'changes': []})[0], 401)
            admin_body = {'effective_at': self.now + 20, 'changes': [
                {'operation': 'withdraw', 'sequence': 2, 'batch_code': 'PC-B', 'reason': '撤回'}]}
            status, administered = ask(site, '/api/admin/batch-mappings', admin_body,
                                      token='terminal-operator')
            self.assertEqual(status, 200, administered)
            self.assertEqual(administered['edition']['generation'], 2)

            status, quote = ask(site, '/api/nursery/batch-quote', self.inquiry)
            self.assertEqual(status, 200, quote)
            self.assertEqual(quote['kind'], 'batch_quote')
            # 撤回 PC-B 后新报价只剩 PB-A；旧回执（签发于撤回前的同一 request_id
            # 已被首次报价缓存）仍可按签发依据回读。
            status, receipt = ask(site, '/api/nursery/batch-receipt?request_id=http-batch-1')
            self.assertEqual(status, 200, receipt)
            self.assertIn('PB-B', [line['batch_id'] for line in receipt['batch_sources']])
            # 用新请求编号在撤回生效后报价，PB-B 已不在（时钟前移以允许更晚的 at）。
            self.clock_value = self.now + 200
            after = dict(self.inquiry, request_id='http-batch-after', at=self.now + 100,
                         amount=100)
            status, later = ask(site, '/api/nursery/batch-quote', after)
            self.assertEqual(status, 200, later)
            self.assertEqual([line['batch_id'] for line in later['batch_sources']], ['PB-A'])

            # 缺少 request_id 的回读返回 400。
            self.assertEqual(ask(site, '/api/nursery/batch-receipt')[0], 400)

    def test_cli_batch_demo_walkthrough_is_green(self):
        command = [sys.executable, '-m', 'nurseryrepair', 'batch-demo']
        env = {'PATH': '/usr/local/bin:/usr/bin:/bin',
               'PYTHONPATH': str(ROOT / 'src'),
               'PYTHONDONTWRITEBYTECODE': '1',
               'HOME': self.temp.name}
        proc = subprocess.run(command, capture_output=True, text=True, env=env, timeout=60, cwd=ROOT)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        report = json.loads(proc.stdout)
        self.assertEqual(report['failed'], 0, json.dumps(report['checks'], ensure_ascii=False))
        self.assertGreaterEqual(report['passed'], 20)

    def test_cli_load_batch_documents_and_batch_quote(self):
        db = Path(self.temp.name) / 'cli.sqlite3'
        env = {'PATH': '/usr/local/bin:/usr/bin:/bin', 'PYTHONPATH': str(ROOT / 'src'),
               'PYTHONDONTWRITEBYTECODE': '1', 'HOME': self.temp.name}
        reg_doc = Path(self.temp.name) / 'reg.json'
        map_doc = Path(self.temp.name) / 'map.json'
        quote_doc = Path(self.temp.name) / 'q.json'
        reg_doc.write_text(json.dumps({'rows': [
            {'registration_id': 'cli-1', 'point': '登记点1', 'batch_code': 'PC-CLI',
             'physical_batch': 'PB-CLI', 'quantity': 12, 'verified_quantity': 12,
             'evidence_complete': True}]}), encoding='utf-8')
        map_doc.write_text(json.dumps({'effective_at': 1780000000, 'changes': [
            {'operation': 'upsert', 'sequence': 1, 'batch_code': 'PC-CLI', 'physical_batch': 'PB-CLI'}]}),
            encoding='utf-8')
        quote_doc.write_text(json.dumps({'request_id': 'cli-quote', 'at': 1780001000,
                                         'amount': 12, 'limit': 4}), encoding='utf-8')

        def run(*args):
            return subprocess.run([sys.executable, '-m', 'nurseryrepair', '--db', str(db), *args],
                                  capture_output=True, text=True, env=env, timeout=30, cwd=ROOT)

        loaded = run('load', 'batch-registrations', str(reg_doc))
        self.assertEqual(loaded.returncode, 0, loaded.stderr)
        mapped = run('load', 'batch-mappings', str(map_doc))
        self.assertEqual(mapped.returncode, 0, mapped.stderr)
        quoted = run('batch-quote', '--input', str(quote_doc))
        self.assertEqual(quoted.returncode, 0, quoted.stderr)
        data = json.loads(quoted.stdout)
        self.assertEqual([line['batch_id'] for line in data['batch_sources']], ['PB-CLI'])
        reread = run('batch-receipt', 'cli-quote')
        self.assertEqual(reread.returncode, 0, reread.stderr)
        self.assertEqual(json.loads(reread.stdout)['request_id'], 'cli-quote')


if __name__ == '__main__':
    unittest.main()
