from collections import defaultdict
from dataclasses import asdict

from ..storage import Problem, as_object, key, many, whole
from .contracts import NurseryInboundChange, NurseryInboundEntry


def change_feed(nursery_register_rows):
    accepted = defaultdict(list)
    supply_sheet_rejects = []
    for line, raw in enumerate(many(nursery_register_rows, 'changes'), 1):
        try:
            nursery_register_row = as_object(raw, 'change')
            seedling_reference = key(nursery_register_row.get('identifier'), 'identifier')
            operation = nursery_register_row.get('operation')
            sequence = whole(nursery_register_row.get('sequence'), 'sequence', 1)
            if operation not in ('upsert', 'withdraw'):
                raise Problem('bad_operation', 'use upsert or withdraw')
            seedling = NurseryInboundEntry.read(nursery_register_row) if operation == 'upsert' else None
            accepted[seedling_reference].append(NurseryInboundChange(line, seedling_reference, sequence, seedling))
        except Problem as error:
            supply_sheet_rejects.append({'row': line, 'reason': error.code})
    return accepted, supply_sheet_rejects


def consolidate(nursery_register_rows, nursery_register_previous):
    accepted, supply_sheet_rejects = change_feed(nursery_register_rows)
    merged = {seedling_reference: dict(state) for seedling_reference, state in nursery_register_previous.items()}
    applied = []
    for seedling_reference, changes in sorted(accepted.items()):
        sequence = max(change.sequence for change in changes)
        latest = [change for change in changes if change.sequence == sequence]
        if any(change.entry != latest[0].entry for change in latest[1:]):
            supply_sheet_rejects.extend({'row': change.row, 'reason': 'conflicting_change'} for change in latest)
            continue
        winner = latest[0]
        next_version = {'sequence': sequence, 'entry': asdict(winner.entry) if winner.entry else None}
        old = merged.get(seedling_reference)
        if old and sequence <= old['sequence']:
            same = NurseryInboundEntry.from_snapshot(old['entry']) if old['entry'] is not None else None
            if sequence != old['sequence'] or same != winner.entry:
                supply_sheet_rejects.append({'row': winner.row, 'reason': 'stale_row_sequence'})
            continue
        merged[seedling_reference] = next_version
        applied.append(seedling_reference)
    return merged, sorted(supply_sheet_rejects, key=lambda rejection: rejection['row']), applied


def restore_heads(prior, latest):
    reset = {seedling_ref: {'sequence': nursery_register_row['sequence'], 'entry': None} for seedling_ref, nursery_register_row in latest.items()}
    for seedling_ref, seedling in prior.items():
        seq = max(seedling['sequence'], reset.get(seedling_ref, {}).get('sequence', 0))
        reset[seedling_ref] = {'sequence':seq, 'entry':seedling['entry']}
    return reset


def visible_entries(nursery_register_version):
    source = nursery_register_version.value or {}
    return tuple(NurseryInboundEntry.from_snapshot(item['entry']) for _, item in sorted(source.items()) if item['entry'] is not None)
