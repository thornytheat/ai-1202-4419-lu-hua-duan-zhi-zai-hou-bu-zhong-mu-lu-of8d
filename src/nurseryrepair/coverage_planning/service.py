from math import isfinite

from ..storage import Problem
from .contracts import CoveragePlanningCandidate, CoveragePlanningDecisionInput
from .selection import explain, plan


class CoveragePlanningDeskDecision:
    def __init__(self, settings):
        self.settings = settings

    def choose(self, seedling_entries, seedling_hits, available_stock_signals, inquiry, planting_request_demand, planting_request, at, coverage_events, control=None):
        by_identifier = {seedling.nursery_lot: seedling for seedling in seedling_entries}
        seedling_candidates = []
        for match in seedling_hits:
            item = by_identifier.get(match.nursery_lot)
            available_stock_feature = available_stock_signals.get(match.nursery_lot)
            if item is None or available_stock_feature is None:
                raise Problem('candidate_context_changed', 'inconsistent catalog, retrieval or feature input', 409)
            seedling_candidates.append(CoveragePlanningCandidate(item, match, available_stock_feature))
        environment = CoveragePlanningDecisionInput(inquiry, planting_request_demand, at, planting_request['limit'], planting_request['subject'],
                                    planting_request['request_id'], tuple(coverage_events), control or {})
        supply_sheet_selection = plan(tuple(seedling_candidates), environment, self.settings)
        self.validate(supply_sheet_selection, by_identifier, environment)
        supply_sheet_selection.details['allocation_notes'] = explain(supply_sheet_selection, seedling_candidates, environment)
        return supply_sheet_selection

    def validate(self, plan_result, indexed, planting_request):
        lines = plan_result.lines
        seedling_refs = tuple(item.candidate.nursery_lot for item in lines)
        if len(set(seedling_refs)) != len(lines) or len(lines) > planting_request.limit:
            raise Problem('invalid_selection_count','candidate count outside limit',409)
        quantity = {item.candidate.nursery_lot:item.quantity for item in lines}
        if any(not 1 <= amount <= indexed[seedling_ref].available_plants for seedling_ref,amount in quantity.items()) or any(
                not isfinite(pick.candidate.feature.value) for pick in lines):
            raise Problem('invalid_selection_quantity','out-of-range forecast or quantity',409)
        if self.settings.get('collective_amount') and sum(quantity.values()) > planting_request.demand.amount:
            raise Problem('invalid_selection_quantity','requested total exceeded',409)
        self.verify_evidence(plan_result,indexed)

    def verify_evidence(self, plan_result, indexed):
        identifiers = [line.candidate.nursery_lot for line in plan_result.lines]
        if not self.settings['citations']:
            return
        source_ids = []
        for span in plan_result.details.get('citations', ()):
            seedling_ref = span['identifier']
            seedling = indexed.get(seedling_ref)
            if seedling is None or seedling.planting_conditions[span['start']:span['end']] != span['quote']:
                raise Problem('citation_changed', 'citation no longer maps to its exact source', 409)
            source_ids.append(seedling_ref)
        if source_ids != identifiers:
            raise Problem('citation_missing', 'every answer must have the matching source span', 409)
