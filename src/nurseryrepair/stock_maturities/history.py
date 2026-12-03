from collections import Counter, defaultdict
from dataclasses import asdict

from ..storage import Problem, many
from .contracts import CURRENT, LEGACY, StockMaturitiesFeature, StockMaturitiesObservation


def reconcile(existing, supplied):
    from itertools import groupby

    nursery_register = {StockMaturitiesObservation(**nursery_register_data).unique_key: nursery_register_data for nursery_register_data in existing}
    invalid = []
    changes = []
    for offset, supply_sheet_form in enumerate(many(supplied, 'rows'), start=1):
        try:
            nursery_register_row = StockMaturitiesObservation.read(supply_sheet_form)
        except Problem as rejected:
            invalid.append(dict(row=offset, reason=rejected.code))
            continue
        changes.append((nursery_register_row.unique_key, offset, asdict(nursery_register_row)))
    for seedling_ref, batch in groupby(sorted(changes, key=lambda change: change[:2]), key=lambda change: change[0]):
        gathered = list(batch)
        representative = gathered[0][2]
        if (seedling_ref in nursery_register and nursery_register[seedling_ref] != representative) or any(answer != representative for _, _, answer in gathered):
            invalid += [dict(row=offset, reason='conflicting_observation') for _, offset, _ in gathered]
        else:
            nursery_register[seedling_ref] = representative
    return [nursery_register[seedling_ref] for seedling_ref in sorted(nursery_register)], sorted(invalid, key=lambda issue: issue['row'])


def normalized(nursery_register_row, settings):
    if nursery_register_row.schema == 2 and nursery_register_row.unit == CURRENT:
        available_stock_value = nursery_register_row.value
    elif nursery_register_row.schema == 1 and nursery_register_row.unit == LEGACY:
        available_stock_value = nursery_register_row.value * settings['legacy_factor']
    else:
        return None
    if not 0 <= available_stock_value <= settings['signal_max']:
        return None
    return round(available_stock_value, 8)


def select(nursery_register_history, at, available_stock_baseline, settings):
    fresh_count = 0
    known_count = 0
    published = []
    for signal in nursery_register_history:
        if max(signal.sampled, signal.received) > at:
            continue
        known_count += 1
        if signal.sampled + settings['feature_ttl'] <= at:
            continue
        fresh_count += 1
        converted = normalized(signal, settings)
        if converted is not None:
            published.append((signal, converted))
    if published:
        return live_feature(published, at, settings)
    code = 'no_observation_as_of'
    if known_count:
        code = 'incompatible_schema' if fresh_count else 'expired_observation'
    return StockMaturitiesFeature(available_stock_baseline, 'baseline', None, code)


def live_feature(usable, at, settings):
    by_origin = {}
    for available_stock_sample, available_stock_value in sorted(usable, key=lambda seedling_record: (seedling_record[0].sampled, seedling_record[0].received, seedling_record[0].schema)):
        by_origin[available_stock_sample.origin] = (available_stock_sample, available_stock_value)
    ordered = sorted(by_origin.values(), key=lambda item: item[1])
    nursery_register_row, amount = ordered[max(0, (len(ordered) * settings['quantile_pct'] + 99) // 100 - 1)]
    return StockMaturitiesFeature(amount, 'quantile', at - nursery_register_row.sampled, None, ((nursery_register_row.origin, nursery_register_row.sampled),))


def partition_observations(nursery_register_version, requested):
    """Bridge one edition to the current possible items and drop all unrelated histories."""
    seedling_candidates = {seedling.nursery_lot: [] for seedling in requested}
    for snapshot in nursery_register_version.value or ():
        seedling_ref = snapshot['nursery_lot']
        if seedling_ref in seedling_candidates:
            seedling_candidates[seedling_ref].append(StockMaturitiesObservation(**snapshot))
    return seedling_candidates


def selection_counts(available_stock_signals):
    active = {key: available_stock_feature for key, available_stock_feature in available_stock_signals.items() if available_stock_feature.reason is None}
    unavailable = [key for key in sorted(available_stock_signals) if key not in active]
    report = {'nursery_report_missing': unavailable}
    report['confirmed_plant_quantity'] = round(sum(item.value for item in active.values()),6)
    report['source_sample_counts'] = {
        key: len(available_stock_feature.observations) for key,available_stock_feature in active.items()
    }
    estimated = sum(max(0,int(nursery_register_row.value)) for nursery_register_row in available_stock_signals.values())
    proven = sum(max(0,int(nursery_register_row.value)) for nursery_register_row in active.values())
    report['stock_measured_vs_planned'] = [proven,estimated]
    report['low_in_verified_nurseries'] = sorted(key for key,quantity in active.items() if quantity.value<4)
    report['estimate_share'] = round((estimated-proven)/estimated,6) if estimated else None
    return report


def freshness(available_stock_signals, horizon):
    updated = []
    near_expiry = []
    unsampled = []
    for reference, measurement in sorted(available_stock_signals.items()):
        if measurement.age is None:
            unsampled.append(reference)
            continue
        if measurement.age * 2 >= horizon:
            near_expiry.append(reference)
        else:
            updated.append(reference)
    return {'within_half_ttl': updated, 'older_readings': near_expiry, 'baseline_only': unsampled}
