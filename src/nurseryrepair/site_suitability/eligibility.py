from collections import Counter, defaultdict

from ..planting_intent.contracts import fold


def active_policy(gates, at, allocator):
    suspended = defaultdict(list)
    audience = {'public'}
    for gate in gates:
        if not gate.delivery_from <= at < gate.delivery_until:
            continue
        if gate.kind == 'allow':
            allocator_principal, role = gate.subject.split(':', 1)
            if allocator_principal == allocator:
                audience.add(role)
        else:
            suspended[(gate.selector, gate.subject)].append(gate.reason)
    return audience, suspended


def blocked(seedling, policies):
    # Item-level documentation wins over location-wide restrictions in explanations.
    for seedling_name in ('identifier', 'source', 'district', 'category'):
        seedling_hits = policies.get((seedling_name, getattr(seedling, {'identifier': 'nursery_lot', 'district': 'delivery_district', 'category': 'propagation_type'}.get(seedling_name, seedling_name))))
        if seedling_hits:
            return sorted(seedling_hits)[0]
    return None


def prefilter(seedling_entries, gates, planting_request_terms, planting_request_demand, at, settings):
    viewer, lock_table = active_policy(gates, at, planting_request_demand.actor)
    by_result = defaultdict(list)
    for seedling_record in seedling_entries:
        scopes = set(seedling_record.municipal_roles)
        if scopes & viewer:
            suspension = blocked(seedling_record, lock_table)
            if suspension is None:
                suspension = structural_reason(seedling_record, planting_request_demand, planting_request_terms, at)
            if suspension is None:
                suspension = domain_reason(seedling_record, planting_request_demand, settings)
            by_result[suspension].append(seedling_record)
    inventory = tuple(by_result.pop(None, ()))
    return inventory, {cause: len(by_result[cause]) for cause in sorted(by_result)}


def structural_reason(seedling, planting_request_demand, planting_request_terms, at):
    if not seedling.delivery_from <= at < seedling.delivery_until:
        return 'window_closed'
    if planting_request_demand.delivery_district and seedling.delivery_district != planting_request_demand.delivery_district:
        return 'district_mismatch'
    if planting_request_demand.propagation_type and seedling.propagation_type != planting_request_demand.propagation_type:
        return 'category_mismatch'
    if seedling.available_plants <= 0:
        return 'no_capacity'
    source = fold(' '.join((seedling.nursery_lot, seedling.batch_label, seedling.planting_conditions, *seedling.species_terms)))
    if planting_request_terms.anchors and not all(anchor in source for anchor in planting_request_terms.anchors):
        return 'wrong_model'
    if any(term in source for term in planting_request_terms.excluded):
        return 'excluded_phrase'
    return None


def domain_reason(seedling, planting_request_demand, settings):
    if 'quarantine' in seedling.shipping_restrictions or 'exposed_roots' in seedling.shipping_restrictions:
        return 'nursery_batch_quarantined'
    if planting_request_demand.tray_capacity is not None and seedling.tray_capacity < planting_request_demand.tray_capacity:
        return 'planting_tray_limit'
    return None
