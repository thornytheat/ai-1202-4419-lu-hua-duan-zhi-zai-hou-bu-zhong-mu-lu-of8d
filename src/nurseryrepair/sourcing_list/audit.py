from collections import Counter
from dataclasses import asdict
import json

from ..storage import Problem, fingerprint
from .contracts import SourcingListBinding


OUTPUT = 'planting_sources'


def assemble(planting_request, planting_request_terms, seedling_hits, replanting_review, supply_sheet, binding, lookup):
    grower_result = supply_sheet.describe()
    seedling_candidates = grower_result.pop('items')
    response = {'planting_sources':seedling_candidates,'outcome':grower_result.pop('status'),'details':grower_result}
    response.update(request_id=planting_request['request_id'],subject=planting_request['subject'],as_of=planting_request['at'])
    response['binding'] = binding.describe()
    response['rejected'] = replanting_review.reasons
    response['eligible_count'] = len(replanting_review.accepted)
    response['retrieval'] = dict(channels=seedling_hits.channels,fallback=seedling_hits.reason,diagnostics=seedling_hits.diagnostics)
    response['query'] = dict(normalized=planting_request_terms.text,replacements=planting_request_terms.replacements,anchors=planting_request_terms.anchors)
    response['referenced_receipt'] = planting_request.get('from_request') if planting_request_terms.continuation else None
    response['context_terms'] = tuple(dict.fromkeys((*planting_request_terms.terms,*planting_request_terms.context_terms)))
    response['selection'] = lookup(seedling_candidates,planting_request,grower_result)
    return response


def verified(grower_result, versions):
    supply_sheet_form = grower_result['binding']
    holder = SourcingListBinding(supply_sheet_form['query_editions'], supply_sheet_form['live_editions'], supply_sheet_form['retrieval_key'])
    outdated = holder.outdated(versions)
    if outdated:
        raise Problem('edition_changed', ', '.join(outdated), 409)
    return grower_result


def event_target(grower_result, item, kind):
    if kind == 'zero_results':
        if item or grower_result[OUTPUT]:
            raise Problem('unexpected_result_feedback', 'zero_results requires an empty result')
        return ''
    if item not in {line['identifier'] for line in grower_result[OUTPUT]}:
        raise Problem('item_not_presented', 'item is not part of this receipt')
    return grower_result['details'].get('delivery_keys', {}).get(item, item)


def occurrences(nursery_register_transaction, allocator, subject, at, window, kinds, global_events):
    marks = ','.join('?' for _ in kinds)
    audience = '' if global_events else " AND principal=? AND json_extract(extra,'$.subject')=?"
    venue_args = () if global_events else (allocator,subject)
    audit = nursery_register_transaction.sql.execute('SELECT kind,item_id,happened FROM actions WHERE happened>? AND happened<=? '
                           f'AND kind IN ({marks})'+audience+' ORDER BY happened DESC,action_id LIMIT 4000',
                           (max(0, at-window),at,*kinds,*venue_args))
    return tuple(map(dict,audit))


def action_signature(action):
    return fingerprint(asdict(action))


def pick_totals(picks):
    supply_sheet_chosen = Counter()
    allocated = 0
    for item in picks:
        supply_sheet_chosen[item['source']] += 1
        allocated += item['quantity']
    return supply_sheet_chosen, allocated


def outcome_view(picks, planting_request, nursery_register_data):
    by_source, units = pick_totals(picks)
    return {'allocated_seedlings': units, 'grower_count': len(by_source), 'open_quantity': max(0, planting_request['amount'] - units)}
