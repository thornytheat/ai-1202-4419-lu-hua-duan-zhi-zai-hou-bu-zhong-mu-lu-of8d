from dataclasses import asdict
from itertools import groupby

from ..storage import Problem, many
from .contracts import SiteSuitabilityGate, SiteSuitabilityReview
from .eligibility import prefilter


def compiled_gates(nursery_register_rows):
    warnings = []
    parsed = []
    for position, nursery_register_row in enumerate(many(nursery_register_rows, 'rules'), 1):
        try:
            gate = SiteSuitabilityGate.read(nursery_register_row)
            if gate.kind == 'allow':
                parts = gate.subject.split(':')
                if len(parts) != 2 or not all(parts) or parts[0] == 'reader':
                    raise Problem('invalid_grant', 'grant subject must be principal:role')
            parsed.append(gate)
        except Problem as error:
            warnings.append({'row': position, 'reason': error.code})
    from collections import defaultdict

    groups = defaultdict(list)
    for seedling in parsed:
        groups[(seedling.kind,seedling.subject,seedling.selector,seedling.reason)].append((seedling.delivery_from,seedling.delivery_until))
    output = []
    for (kind,subject,selector,reason), region in sorted(groups.items()):
        end = None
        for left,right in sorted(region):
            if end is None or left > end:
                if end is not None:
                    output.append(SiteSuitabilityGate(selector,subject,kind,start,end,reason))
                start,end = left,right
            else:
                end = max(end,right)
        output.append(SiteSuitabilityGate(selector,subject,kind,start,end,reason))
    return output, warnings



class SiteSuitabilityRestrictions:
    def __init__(self, settings):
        self.settings = settings

    def update(self, nursery_register_transaction, supply_sheet_form):
        rules = supply_sheet_form.get('rules')
        parsed, supply_sheet_rejects = compiled_gates(rules)
        # An invalid replacement must never silently drop an active closure or ACL.
        if supply_sheet_rejects:
            raise Problem('invalid_restrictions', f'invalid policy rows: {supply_sheet_rejects}')
        nursery_register_edition = nursery_register_transaction.append('restrictions', supply_sheet_form.get('expected_generation'), supply_sheet_form.get('effective_at'),
                            [asdict(gate) for gate in parsed])
        return {'edition': nursery_register_edition.marker, 'rules': len(parsed), 'rejected': supply_sheet_rejects}

    def apply(self, nursery_register_transaction, seedling_entries, planting_request_terms, planting_request_demand, at):
        nursery_register_edition = nursery_register_transaction.edition('restrictions', at=at)
        gates = tuple(SiteSuitabilityGate(**rule) for rule in nursery_register_edition.value or ())
        supply_sheet_issued, supply_sheet_rejects = prefilter(seedling_entries, gates, planting_request_terms, planting_request_demand, at, self.settings)
        return SiteSuitabilityReview(supply_sheet_issued, supply_sheet_rejects, nursery_register_edition.marker)

    def covers(self, nursery_register_transaction, allocator_principal, seedling_entries, at):
        from .eligibility import active_policy, blocked

        stored = nursery_register_transaction.edition('restrictions', at=at)
        grants, suspended = active_policy(tuple(SiteSuitabilityGate(**nursery_register_row) for nursery_register_row in stored.value or ()), at, allocator_principal)
        return {seedling.nursery_lot for seedling in seedling_entries if seedling.delivery_from <= at < seedling.delivery_until and
                grants.intersection(seedling.municipal_roles) and not blocked(seedling, suspended)}
