import json

from ..storage import Problem, encoded, fingerprint
from .audit import action_signature, assemble, event_target, occurrences, outcome_view, verified
from .contracts import SourcingListAction


class SourcingListReceipts:
    def __init__(self, settings):
        self.settings = settings

    def request_key(self, planting_request):
        # An omitted time stays absent from the retry signature.
        return fingerprint(planting_request)

    def cached(self, nursery_register_transaction, allocator, request_id, digest, editions):
        nursery_register_previous = nursery_register_transaction.receipt(allocator, request_id)
        if nursery_register_previous is None:
            return None
        token, grower_result = nursery_register_previous
        if digest != token:
            raise Problem('request_conflict', 'same request_id with different parameters', 409)
        return verified(grower_result, editions)

    def retrieve(self, nursery_register_transaction, allocator, request_id, editions):
        stored = nursery_register_transaction.receipt(allocator, request_id)
        if stored is None:
            raise Problem('receipt_missing', 'no receipt for the current reader', 404)
        return verified(stored[1], editions)

    def write(self, nursery_register_transaction, allocator, planting_request, digest, planting_request_terms, seedling_hits, replanting_review, supply_sheet, binding):
        grower_result = assemble(planting_request, planting_request_terms, seedling_hits, replanting_review, supply_sheet, binding, outcome_view)
        nursery_register_transaction.save_receipt(allocator, planting_request['request_id'], digest, grower_result)
        return json.loads(encoded(grower_result))

    def recheck(self, nursery_register_transaction, grower_result, allocator, now, nursery_register, replanting_constraints):
        saved = {line['identifier'] for line in grower_result['planting_sources']}
        if not saved:
            return grower_result
        generation = grower_result['binding']['query_editions']['catalog']['generation']
        published, current_entries = nursery_register.at(nursery_register_transaction, now)
        if generation != published['generation'] and not self.settings['citations']:
            current_entries = nursery_register.at(nursery_register_transaction, grower_result['as_of'])[1]
        targets = tuple(seedling for seedling in current_entries if seedling.nursery_lot in saved)
        tray_size_permitted = replanting_constraints.covers(nursery_register_transaction, allocator, targets, now)
        if saved != tray_size_permitted:
            raise Problem('eligibility_changed', 'cited or selected entries are no longer available', 409)
        return grower_result

    def history(self, nursery_register_transaction, allocator, subject, at):
        return occurrences(nursery_register_transaction, allocator, subject, at, self.settings['event_horizon'], self.settings['actions'],
                           self.settings['shared_history'])

    def feedback(self, nursery_register_transaction, allocator, raw, time, editions, recheck):
        action = SourcingListAction.read(raw)
        if self.settings['shared_history'] and allocator not in self.settings['feedback_authorities']:
            raise Problem('feedback_authority_required', 'shared attendance requires staff', 403)
        if action.kind not in self.settings['actions']:
            raise Problem('unknown_feedback', action.kind)
        signature = action_signature(action)
        nursery_register_previous = nursery_register_transaction.action(allocator, action.action_id)
        if nursery_register_previous is not None:
            if json.loads(nursery_register_previous['extra'])['signature'] != signature:
                raise Problem('action_conflict', action.action_id, 409)
            return {'action_id': action.action_id, 'recorded_at': nursery_register_previous['happened'], 'duplicate': True}
        answer = recheck(self.retrieve(nursery_register_transaction, allocator, action.request_id, editions))
        if time < answer['as_of']:
            raise Problem('early_feedback', 'feedback cannot precede the decision')
        tray_size_target = event_target(answer, action.item_id, action.kind)
        routing = answer['details'].get('routing', {})
        nursery_register_transaction.save_action(allocator, action.action_id, action.request_id, tray_size_target, action.kind, time,
                       {'signature': signature, 'subject': answer['subject'], 'note': action.note,
                        'variant': routing.get('variant'), 'experiment': routing.get('name')})
        return {'action_id': action.action_id, 'recorded_at': time, 'duplicate': False}
