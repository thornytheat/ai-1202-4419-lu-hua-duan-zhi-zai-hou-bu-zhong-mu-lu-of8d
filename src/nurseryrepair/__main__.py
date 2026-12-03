import argparse
import json
import logging
import os
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory

from .desk import NurseryDesk
from .fixtures import load_scenario, load_settings, stage_initial, walkthrough
from .server import Service, credentials
from .storage import Problem


def parser():
    root = argparse.ArgumentParser(prog='nurseryrepair', description='绿化断枝灾后补种目录')
    root.add_argument('--db', default=os.environ.get('SEARCH_DB', 'state/desk.sqlite3'))
    root.add_argument('--settings', type=Path)
    commands = root.add_subparsers(dest='command', required=True)
    demo = commands.add_parser('demo', help='run the local business walkthrough')
    demo.add_argument('--dirty', action='store_true', help='apply a second edition with late and invalid rows')
    batch_demo = commands.add_parser('batch-demo', help='run the physical-batch registration, mapping and evidence walkthrough')
    batch_demo.add_argument('--settings', type=Path)
    serve = commands.add_parser('serve', help='run the HTTP JSON service')
    serve.add_argument('--host', default='127.0.0.1')
    serve.add_argument('--port', type=int, default=8000)
    serve.add_argument('--seed', action='store_true')
    commands.add_parser('seed', help='load the local business register into an empty database')
    commands.add_parser('versions', help='show scheduled and active editions')
    inquiry = commands.add_parser('nursery', help='evaluate a nursery request')
    inquiry.add_argument('text', nargs='?')
    inquiry.add_argument('--input', type=Path, help='request JSON file containing filters and an optional as-of epoch')
    inquiry.add_argument('--request-id')
    inquiry.add_argument('--actor', default='reader')
    receipt = commands.add_parser('receipt', help='read a decision while its original editions remain valid')
    receipt.add_argument('request_id')
    receipt.add_argument('--actor', default='reader')
    batch_quote = commands.add_parser('batch-quote', help='quote by physical nursery batches with evidence-aware allocation')
    batch_quote.add_argument('text', nargs='?')
    batch_quote.add_argument('--input', type=Path, help='batch inquiry JSON file')
    batch_quote.add_argument('--request-id')
    batch_quote.add_argument('--actor', default='reader')
    batch_receipt = commands.add_parser('batch-receipt', help='read a frozen batch quote by its issuance basis')
    batch_receipt.add_argument('request_id')
    batch_receipt.add_argument('--actor', default='reader')
    feedback = commands.add_parser('feedback', help='record an action about a presented result')
    feedback.add_argument('input', type=Path)
    feedback.add_argument('--actor', default='reader')
    upload = commands.add_parser('load', help='apply a versioned operational document')
    upload.add_argument('operation', choices=('stage', 'publish', 'restore', 'lexicon', 'restrictions',
                                              'observations', 'batch-registrations', 'batch-mappings',
                                              'batch_registrations', 'batch_mappings'))
    upload.add_argument('input', type=Path)
    return root


def document(file):
    with file.open(encoding='utf-8') as handle:
        return json.load(handle)


def command(args):
    settings = load_settings(args.settings)
    if args.command == 'demo':
        with TemporaryDirectory(prefix='nurseryrepair-') as home:
            desk = NurseryDesk(Path(home)/'walkthrough.sqlite3', settings)
            return walkthrough(desk, args.dirty)
    if args.command == 'batch-demo':
        from .batch_registry.walkthrough import run_batch_walkthrough
        with TemporaryDirectory(prefix='nursery-batch-') as home:
            desk = NurseryDesk(Path(home)/'batch-walkthrough.sqlite3', settings)
            return run_batch_walkthrough(desk)
    desk = NurseryDesk(args.db, settings)
    if args.command == 'serve':
        if args.seed:
            stage_initial(desk, load_scenario())
        logging.basicConfig(level=logging.INFO)
        operator, readers = credentials()
        with Service((args.host, args.port), desk, operator, readers) as server:
            LOG_ADDRESS = server.server_address
            print(json.dumps({'service': 'nurseryrepair', 'host': LOG_ADDRESS[0], 'port': LOG_ADDRESS[1], 'status': 'listening'}), flush=True)
            try:
                server.serve_forever()
            except KeyboardInterrupt:
                return None
        return None
    if args.command == 'seed':
        return {'seeded': stage_initial(desk, load_scenario()), 'editions': desk.editions()}
    if args.command == 'versions':
        return desk.editions()
    if args.command == 'receipt':
        return desk.receipt(args.actor, args.request_id)
    if args.command == 'batch-receipt':
        return desk.batch_receipt(args.actor, args.request_id)
    if args.command == 'feedback':
        return desk.feedback(args.actor, document(args.input))
    if args.command == 'load':
        return desk.manage(args.operation, document(args.input))
    if args.command == 'batch-quote':
        request = document(args.input) if args.input else {'text': args.text, 'request_id': args.request_id}
        return desk.batch_quote(request, args.actor)
    if args.input:
        request = document(args.input)
    else:
        request = {'text': args.text, 'request_id': args.request_id}
    return desk.search(request, args.actor)


def main():
    args = parser().parse_args()
    try:
        out = command(args)
        if out is not None:
            print(json.dumps(out, ensure_ascii=False, indent=2, allow_nan=False))
        return 0
    except (ValueError, OSError, sqlite3.Error) as error:
        print(json.dumps({'error': error.code if isinstance(error, Problem) else 'operation_failed',
                          'detail': str(error)}, ensure_ascii=False), file=sys.stderr)
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
