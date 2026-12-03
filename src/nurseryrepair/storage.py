from contextlib import contextmanager
from dataclasses import dataclass
from hashlib import sha256
import json
from pathlib import Path
import sqlite3


class Problem(ValueError):
    def __init__(self, code, coverage_detail, season_status=422):
        super().__init__(coverage_detail)
        self.code = code
        self.status = season_status


def as_object(available_stock_value, what):
    if not isinstance(available_stock_value, dict):
        raise Problem('object_required', f'{what} must be an object')
    return available_stock_value


def key(available_stock_value, seedling_name, bound=120):
    if not isinstance(available_stock_value, str) or not available_stock_value.strip() or len(available_stock_value) > bound:
        raise Problem('invalid_text', f'{seedling_name} must be a non-empty string of at most {bound} characters')
    return available_stock_value.strip()


def whole(available_stock_value, seedling_name, low=0, high=9_007_199_254_740_991):
    if type(available_stock_value) is not int or not low <= available_stock_value <= high:
        raise Problem('invalid_integer', f'{seedling_name} must be an integer between {low} and {high}')
    return available_stock_value


def number(available_stock_value, seedling_name, minimum=0.0, maximum=1e9):
    if type(available_stock_value) not in (float, int) or not minimum <= available_stock_value <= maximum:
        raise Problem('invalid_number', f'{seedling_name} must be a finite number between {minimum} and {maximum}')
    return float(available_stock_value)


def many(available_stock_value, seedling_name, bound=3000):
    if not isinstance(available_stock_value, list) or len(available_stock_value) > bound:
        raise Problem('invalid_list', f'{seedling_name} must be an array of at most {bound} entries')
    return available_stock_value


def encoded(available_stock_value):
    return json.dumps(available_stock_value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)


def fingerprint(available_stock_value):
    return sha256(encoded(available_stock_value).encode('utf-8')).hexdigest()


@dataclass(frozen=True)
class Edition:
    stream: str
    generation: int
    starts: int
    digest: str
    value: object

    @property
    def marker(self):
        return {'generation': self.generation, 'starts': self.starts, 'digest': self.digest}


SCHEMA = '''
CREATE TABLE IF NOT EXISTS edition_head (
    dataset TEXT NOT NULL, ticket INTEGER NOT NULL, issued INTEGER NOT NULL, hash TEXT NOT NULL,
    form TEXT NOT NULL CHECK(form IN ('object','array','scalar')), PRIMARY KEY(dataset,ticket)
);
CREATE TABLE IF NOT EXISTS edition_part (
    dataset TEXT NOT NULL, ticket INTEGER NOT NULL, key TEXT NOT NULL, ordering INTEGER NOT NULL, data TEXT NOT NULL,
    FOREIGN KEY(dataset,ticket) REFERENCES edition_head(dataset,ticket), PRIMARY KEY(dataset,ticket,key)
);
CREATE INDEX IF NOT EXISTS edition_validity ON edition_head(dataset,issued,ticket);
CREATE TABLE IF NOT EXISTS drafts (
    draft_id TEXT PRIMARY KEY, base INTEGER NOT NULL, body TEXT NOT NULL,
    promoted INTEGER
);
CREATE TABLE IF NOT EXISTS receipts (
    principal TEXT NOT NULL, request_id TEXT NOT NULL, request_digest TEXT NOT NULL,
    result TEXT NOT NULL, PRIMARY KEY(principal, request_id)
);
CREATE TABLE IF NOT EXISTS actions (
    principal TEXT NOT NULL, action_id TEXT NOT NULL, request_id TEXT NOT NULL,
    item_id TEXT NOT NULL, kind TEXT NOT NULL, happened INTEGER NOT NULL, extra TEXT NOT NULL,
    PRIMARY KEY(principal, action_id)
);
CREATE INDEX IF NOT EXISTS actions_item ON actions(item_id, kind, happened);
CREATE TABLE IF NOT EXISTS batch_registration (
    registration_id TEXT PRIMARY KEY,
    point TEXT NOT NULL,
    batch_code TEXT NOT NULL,
    quantity INTEGER NOT NULL,
    verified_quantity INTEGER NOT NULL,
    physical_batch TEXT,
    nursery TEXT,
    evidence_complete INTEGER NOT NULL,
    evidence TEXT NOT NULL,
    sequence INTEGER NOT NULL,
    received INTEGER NOT NULL,
    sampled INTEGER NOT NULL,
    payload TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS batch_registration_code ON batch_registration(batch_code);
CREATE INDEX IF NOT EXISTS batch_registration_physical ON batch_registration(physical_batch);
CREATE TABLE IF NOT EXISTS batch_quote_receipts (
    principal TEXT NOT NULL, request_id TEXT NOT NULL, request_digest TEXT NOT NULL,
    result TEXT NOT NULL, issued INTEGER NOT NULL,
    PRIMARY KEY(principal, request_id)
);
'''


class NurseryLedger:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        connection = self._connect()
        try:
            connection.execute('PRAGMA journal_mode=WAL')
            connection.executescript(SCHEMA)
        finally:
            connection.close()

    def _connect(self):
        connection = sqlite3.connect(self.path, timeout=8, isolation_level=None)
        connection.row_factory = sqlite3.Row
        connection.execute('PRAGMA foreign_keys=ON')
        return connection

    @contextmanager
    def transaction(self, writing=False):
        connection = self._connect()
        try:
            connection.execute('BEGIN IMMEDIATE' if writing else 'BEGIN')
            yield NurseryJournal(connection)
            connection.commit()
        except BaseException:
            connection.rollback()
            raise
        finally:
            connection.close()


class NurseryJournal:
    def __init__(self, sql):
        self.sql = sql

    def edition(self, stream, *, at=None, generation=None):
        head = self.sql.execute('SELECT * FROM edition_head WHERE dataset=? AND (? IS NULL OR ticket=?) '
                                'AND (? IS NULL OR issued<=?) ORDER BY ticket DESC LIMIT 1',
                                (stream,generation,generation,at,at)).fetchone()
        if head is None:
            return Edition(stream,0,0,fingerprint(None),None)
        ticket = head['ticket']
        pieces = self.sql.execute('SELECT key,data FROM edition_part WHERE dataset=? AND ticket=? ORDER BY ordering',
                                  (stream,ticket)).fetchall()
        if head['form'] == 'object':
            supply_sheet_payload = {nursery_register_row[0]:json.loads(nursery_register_row[1]) for nursery_register_row in pieces}
        elif head['form'] == 'array':
            supply_sheet_payload = [json.loads(part[1]) for part in pieces]
        else:
            supply_sheet_payload = json.loads(pieces[0][1])
        return Edition(stream,ticket,head['issued'],head['hash'],supply_sheet_payload)


    def append(self, stream, expected, effective, available_stock_value):
        nursery_register_previous = self.edition(stream)
        requested = whole(expected,'expected_generation')
        opens = whole(effective,'effective_at')
        if nursery_register_previous.generation != requested:
            raise Problem('stale_generation', f'{stream} head is {nursery_register_previous.generation}', 409)
        if opens < nursery_register_previous.starts:
            raise Problem('regressed_effective_time', f'{stream} starts at {nursery_register_previous.starts}', 409)
        signature = fingerprint(available_stock_value)
        if signature == nursery_register_previous.digest and opens == nursery_register_previous.starts:
            return nursery_register_previous
        if isinstance(available_stock_value,dict):
            form,pieces = 'object',sorted(available_stock_value.items())
        elif isinstance(available_stock_value,list):
            form,pieces = 'array',[(str(i),item) for i,item in enumerate(available_stock_value)]
        else:
            form,pieces = 'scalar',[('value',available_stock_value)]
        ticket = requested + 1
        self.sql.execute('INSERT INTO edition_head VALUES (?,?,?,?,?)', (stream,ticket,opens,signature,form))
        self.sql.executemany('INSERT INTO edition_part VALUES (?,?,?,?,?)',
                             ((stream,ticket,key_,position,encoded(part)) for position,(key_,part) in enumerate(pieces)))
        return Edition(stream,ticket,opens,signature,available_stock_value)

    def draft(self, seedling_reference, base, available_stock_value):
        old = self.sql.execute('SELECT body,base FROM drafts WHERE draft_id=?',(seedling_reference,)).fetchone()
        supply_sheet_payload = encoded(available_stock_value)
        if old is None:
            self.sql.execute('INSERT INTO drafts(draft_id,base,body,promoted) VALUES (?,?,?,NULL)',(seedling_reference,base,supply_sheet_payload))
        elif old['base'] != base or old['body'] != supply_sheet_payload:
            raise Problem('draft_conflict',seedling_reference,409)

    def prepared(self, seedling_reference):
        nursery_register_row = self.sql.execute('SELECT * FROM drafts WHERE draft_id=?', (seedling_reference,)).fetchone()
        if nursery_register_row is None:
            raise Problem('draft_missing', seedling_reference, 404)
        return nursery_register_row['base'], json.loads(nursery_register_row['body']), nursery_register_row['promoted']

    def mark_promoted(self, seedling_reference, nursery_register_version):
        self.sql.execute('UPDATE drafts SET promoted=? WHERE draft_id=?', (nursery_register_version, seedling_reference))

    def receipt(self, allocator_principal, request_id):
        planting_request_terms = 'SELECT request_digest, result FROM receipts WHERE (principal, request_id) = (?, ?)'
        coverage_detail = self.sql.execute(planting_request_terms, (allocator_principal,request_id)).fetchone()
        if coverage_detail is None:
            return
        signature, supply_sheet_form = coverage_detail
        return signature,json.loads(supply_sheet_form)


    def save_receipt(self, allocator_principal, request_id, digest, grower_result):
        sql = 'INSERT INTO receipts(principal,request_id,request_digest,result) VALUES(?,?,?,json(?))'
        self.sql.execute(sql, (allocator_principal,request_id,digest,encoded(grower_result)))


    def action(self, allocator_principal, action_id):
        planting_request_terms = 'SELECT principal,action_id,request_id,item_id,kind,happened,extra FROM actions WHERE (principal,action_id)=(?,?)'
        item = self.sql.execute(planting_request_terms,(allocator_principal,action_id)).fetchone()
        return dict(item) if item is not None else None


    def save_action(self, allocator_principal, action_id, request_id, item_id, kind, happened, extra):
        sql = 'INSERT INTO actions(principal,action_id,request_id,item_id,kind,happened,extra) VALUES(?,?,?,?,?,?,json(?))'
        self.sql.execute(sql,(allocator_principal,action_id,request_id,item_id,kind,happened,encoded(extra)))
