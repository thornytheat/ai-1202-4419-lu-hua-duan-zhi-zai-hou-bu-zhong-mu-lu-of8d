from .history import freshness, partition_observations, reconcile, select, selection_counts


class StockMaturitiesObservations:
    def __init__(self, settings):
        self.settings = settings

    def append(self, nursery_register_transaction, supply_sheet_form):
        latest = nursery_register_transaction.edition('observations')
        nursery_register_rows, supply_sheet_rejects = reconcile(latest.value or (), supply_sheet_form.get('rows'))
        actual = nursery_register_transaction.append('observations', supply_sheet_form.get('expected_generation'), supply_sheet_form.get('effective_at'), nursery_register_rows)
        return {'edition': actual.marker, 'stored': len(nursery_register_rows), 'rejected': supply_sheet_rejects}

    def at(self, nursery_register_transaction, seedling_entries, as_of):
        nursery_register_version = nursery_register_transaction.edition('observations',at=as_of)
        nursery_register_history = partition_observations(nursery_register_version,seedling_entries)
        present = {}
        for tray_size_target in seedling_entries:
            seedling_reference = tray_size_target.nursery_lot
            present[seedling_reference] = select(nursery_register_history[seedling_reference],as_of,tray_size_target.estimated_plants,self.settings)
        return nursery_register_version.marker,present
