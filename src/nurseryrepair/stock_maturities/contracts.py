from dataclasses import dataclass

from ..storage import Problem, as_object, key, number, whole

LABEL = 'available'
CURRENT = 'unit'
LEGACY = 'tray'


@dataclass(frozen=True)
class StockMaturitiesObservation:
    nursery_lot: str
    sampled: int
    received: int
    schema: int
    unit: str
    value: float
    origin: str

    @classmethod
    def read(cls, raw):
        nursery_register_row = as_object(raw, 'observation')
        if nursery_register_row.get('field') != LABEL:
            raise Problem('unknown_feature', LABEL)
        sampled = whole(nursery_register_row.get('sampled'), 'sampled')
        received = whole(nursery_register_row.get('received'), 'received')
        if received < sampled:
            raise Problem('observation_clock_order', 'received before sampling')
        unit = key(nursery_register_row.get('unit'), 'unit')
        schema = whole(nursery_register_row.get('schema'), 'schema', 1, 100)
        available_stock_value = number(nursery_register_row.get('value'), 'value')
        return cls(key(nursery_register_row.get('identifier'), 'identifier'), sampled, received,
                   schema, unit, available_stock_value, key(nursery_register_row.get('origin'), 'origin'))

    @property
    def unique_key(self):
        return self.nursery_lot, self.sampled, self.received, self.schema, self.origin


@dataclass(frozen=True)
class StockMaturitiesFeature:
    value: float
    source: str
    age: int | None
    reason: str | None
    observations: tuple[tuple[str, int], ...] = ()

    def describe(self):
        return {'field': LABEL, 'value': self.value, 'unit': CURRENT, 'source': self.source,
                'age': self.age, 'reason': self.reason, 'observations': self.observations}
