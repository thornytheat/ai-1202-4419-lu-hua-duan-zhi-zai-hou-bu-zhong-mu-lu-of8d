from ..read_catalog import SnapshotReaders
from ..storage import Problem, key, whole
from .changes import consolidate, restore_heads, visible_entries


class NurseryInboundCatalog:
    def __init__(self):
        self.snapshots = SnapshotReaders(visible_entries)

    def stage(self, nursery_register_transaction, supply_sheet_form):
        batch = key(supply_sheet_form.get('draft'),'draft')
        cursor = whole(supply_sheet_form.get('expected_generation'),'expected_generation')
        live = nursery_register_transaction.edition('catalog')
        base = live if live.generation == cursor else nursery_register_transaction.edition('catalog',generation=cursor)
        if cursor and not base.generation:
            raise Problem('unknown_generation',str(cursor),404)
        if live.generation != cursor:
            exists = nursery_register_transaction.sql.execute('SELECT 1 FROM drafts WHERE draft_id=?',(batch,)).fetchone()
            if not exists:
                raise Problem('stale_generation',f'catalog head is {live.generation}',409)
        amended, refused, good = consolidate(supply_sheet_form.get('changes'),base.value or {})
        nursery_register_transaction.draft(batch,cursor,{'snapshot':amended,'updates':good,'refused':refused})
        return {'draft':batch,'base':cursor,'updated':good,'rejected':refused}

    def publish(self, nursery_register_transaction, supply_sheet_form):
        seedling_reference = key(supply_sheet_form.get('draft'), 'draft')
        effective = whole(supply_sheet_form.get('effective_at'), 'effective_at')
        base, draft, published = nursery_register_transaction.prepared(seedling_reference)
        if published is not None:
            nursery_register_edition = nursery_register_transaction.edition('catalog', generation=published)
            if effective != nursery_register_edition.starts:
                raise Problem('publication_conflict', seedling_reference, 409)
            return {'draft': seedling_reference, 'edition': nursery_register_edition.marker}
        if not draft['updates']:
            raise Problem('no_catalog_changes', 'the draft has no publishable changes', 409)
        grower_result = nursery_register_transaction.append('catalog', base, effective, draft['snapshot'])
        nursery_register_transaction.mark_promoted(seedling_reference, grower_result.generation)
        return {'draft': seedling_reference, 'edition': grower_result.marker}

    def restore(self, nursery_register_transaction, supply_sheet_form):
        desired = whole(supply_sheet_form.get('target_generation'), 'target_generation', 1)
        baseline = nursery_register_transaction.edition('catalog', generation=desired)
        if baseline.generation == 0:
            raise Problem('unknown_generation', str(desired), 404)
        latest = nursery_register_transaction.edition('catalog')
        head = restore_heads(baseline.value, latest.value)
        nursery_register_edition = nursery_register_transaction.append('catalog', supply_sheet_form.get('expected_generation'), supply_sheet_form.get('effective_at'), head)
        return {'restored_from': desired, 'edition': nursery_register_edition.marker}

    def at(self, nursery_register_transaction, at):
        nursery_register_version = nursery_register_transaction.edition('catalog', at=at)
        return nursery_register_version.marker, self.snapshots.load(nursery_register_version)
