from collections import Counter
from dataclasses import replace
from itertools import groupby
from math import log1p

from .contracts import CoveragePlanningDecision, CoveragePlanningLine


def ordered(seedling_candidates, penalty):
    return sorted(seedling_candidates, key=lambda item: (*penalty(item), -item.match.relevance, item.nursery_lot))


def allocate(seedling_candidates, limit, amount, reason):
    remaining = amount
    accepted = []
    for seedling_candidate in seedling_candidates:
        allocated = min(remaining, seedling_candidate.entry.available_plants)
        if allocated > 0:
            accepted.append(CoveragePlanningLine(seedling_candidate, allocated, reason))
            remaining -= allocated
        if remaining == 0 or len(accepted) == limit:
            break
    return tuple(accepted), remaining


def placed(beds_records, limit, quantity, why):
    return tuple(CoveragePlanningLine(item, quantity, why) for item in beds_records[:limit])


def diversify(beds_records, limit, per_group, attribute, penalty):
    remaining = list(beds_records)
    used = Counter()
    supply_sheet_issued = []
    while remaining and len(supply_sheet_issued) < limit:
        valid = [item for item in remaining if used[getattr(item.entry, attribute)] < per_group]
        if not valid:
            break
        choice = min(valid, key=lambda c: (*penalty(c, used[getattr(c.entry, attribute)]),
                                           -c.match.relevance, c.nursery_lot))
        used[getattr(choice.entry, attribute)] += 1
        remaining.remove(choice)
        supply_sheet_issued.append(choice)
    return supply_sheet_issued, dict(used)


def plan(seedling_candidates, view, settings):
    if not seedling_candidates:
        return CoveragePlanningDecision(reasons={'no_candidates': 1})
    return decide(seedling_candidates, view, settings)


allocation_reason = 'nursery_supply_covered'


def supply(seedling_candidate):
    return min(seedling_candidate.entry.available_plants, int(seedling_candidate.feature.value))


def order_cost(seedling_candidate):
    return round(1000 * (1 - seedling_candidate.entry.stock_grade))


def decide(seedling_candidates, view, settings):
    supply_sheet_chosen, rest = grouped_cover(seedling_candidates, view.demand.amount, view.limit)
    return CoveragePlanningDecision(supply_sheet_chosen, 'planting_covered' if not rest else 'partial_nursery_supply',
                    details={'source_count': len(supply_sheet_chosen), 'units_to_source': rest})

def grouped_cover(seedling_candidates, tray_size_target, limit):
    # Keep the strongest offer per origin and reachable total. Above target only the excess matters.
    groups = {}
    for item in seedling_candidates:
        groups.setdefault(item.entry.source, []).append(item)
    reachable = {(0, 0): (0, (), ())}
    for _, seedling_entries in sorted(groups.items()):
        next_states = dict(reachable)
        for (size, fulfilled), (cost, ids, bundle) in reachable.items():
            if size == limit or fulfilled == tray_size_target:
                continue
            for seedling_candidate in seedling_entries:
                quantity = min(tray_size_target - fulfilled, supply(seedling_candidate))
                if quantity <= 0:
                    continue
                next_key = (size + 1, fulfilled + quantity)
                grower_result = (cost + order_cost(seedling_candidate), tuple(sorted((*ids, seedling_candidate.nursery_lot))),
                          (*bundle, (seedling_candidate, quantity)))
                if next_key not in next_states or grower_result[:2] < next_states[next_key][:2]:
                    next_states[next_key] = grower_result
            reachable = next_states
    supply_sheet_issued = min(reachable, key=lambda slot: (-slot[1], slot[0], *reachable[slot][:2]))
    return tuple(CoveragePlanningLine(seedling_candidate, quantity, allocation_reason)
                 for seedling_candidate, quantity in reachable[supply_sheet_issued][2]), tray_size_target - supply_sheet_issued[1]


def explain(plan, seedling_candidates, view):
    supply_sheet_chosen = {line.candidate.entry.source:line.quantity for line in plan.lines}
    trays = sum(int(item.feature.value) for item in seedling_candidates)
    return {'can_ship_by_nursery':supply_sheet_chosen,'maximum_stock_before_source_constraints':trays,
            'coverage_share':sum(supply_sheet_chosen.values())/view.demand.amount}


# 实物批次的证据分层配苗裁决（M8）与本模块的候选编排同属“配苗检索”裁决层，
# 在此重新导出，方便按 coverage_planning.selection 的既有导入习惯调用。
from .batch_allocation import (  # noqa: E402
    BatchOfferDecision, BatchOfferLine, BatchSupply, batch_risk_decision,
    classify_evidence, decide_batch_offers)

__all__ = ['ordered', 'allocate', 'placed', 'diversify', 'plan', 'decide', 'grouped_cover',
           'explain', 'BatchSupply', 'BatchOfferLine', 'BatchOfferDecision',
           'decide_batch_offers', 'batch_risk_decision', 'classify_evidence']
