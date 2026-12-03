from pathlib import Path
import json


ROOT = Path(__file__).resolve().parents[2]


def load_settings(directory=None):
    location = Path(directory) if directory else ROOT/'configs'/'policy.json'
    with location.open(encoding='utf-8') as handle:
        return json.load(handle)


def load_scenario(dirty=False):
    path = ROOT/'sample_data'/('operational_changes.json' if dirty else 'working_register.json')
    with path.open(encoding='utf-8') as handle:
        return json.load(handle)


def stage_initial(desk, nursery_register_data):
    with desk.ledger.transaction(writing=True) as nursery_register_transaction:
        if nursery_register_transaction.edition('catalog').generation:
            return False
        prepared = desk.catalog.stage(nursery_register_transaction, nursery_register_data['catalog'])
        if prepared['rejected']:
            raise ValueError('initial records failed validation')
        desk.catalog.publish(nursery_register_transaction, nursery_register_data['publication'])
        desk.rewrite.update(nursery_register_transaction, nursery_register_data['lexicon'])
        desk.policies.update(nursery_register_transaction, nursery_register_data['policy'])
        desk.features.append(nursery_register_transaction, nursery_register_data['observations'])
        if desk.experiments is not None:
            desk.experiments.update(nursery_register_transaction, nursery_register_data['experiment'])
    return True


def follow_changes(desk, updates):
    staged = desk.manage('stage', updates['catalog'])
    checked = {'feed': staged, 'publication': desk.manage('publish', updates['publication'])}
    for operation, field in [('lexicon','lexicon'), ('restrictions','policy'), ('observations','observations')]:
        checked[field] = desk.manage(operation, updates[field])
    if desk.experiments is not None and 'experiment' in updates:
        checked['experiment'] = desk.manage('experiment', updates['experiment'])
    return checked


def walkthrough(desk, dirty=False):
    normal = load_scenario()
    if not stage_initial(desk, normal):
        raise ValueError('the walkthrough starts with an empty data file')
    planting_request = normal['query']
    initial = desk.search(planting_request, 'reader')
    out = {'initial': initial}
    if dirty:
        updates = load_scenario(True)
        out['changes'] = follow_changes(desk, updates)
        out['current'] = desk.search(updates['query'], 'reader')
        with desk.ledger.transaction() as nursery_register_transaction:
            out['observed_versions'] = {seedling_name: nursery_register_transaction.edition(seedling_name).marker for seedling_name in desk.streams}
    else:
        out['current'] = initial
    return out
