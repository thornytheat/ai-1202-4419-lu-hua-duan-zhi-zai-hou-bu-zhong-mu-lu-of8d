from dataclasses import dataclass

from ..storage import Problem, as_object, key, many, number, whole

MEASURE = 'units'


def words(nursery_register_row, field, default=None):
    supplied = nursery_register_row.get(field, [] if default is None else default)
    return tuple(sorted({key(available_stock_value, field) for available_stock_value in many(supplied, field, 64)}))


@dataclass(frozen=True)
class NurseryInboundEntry:
    nursery_lot: str
    batch_label: str
    planting_conditions: str
    source: str
    delivery_district: str
    propagation_type: str
    species_terms: tuple[str, ...]
    municipal_roles: tuple[str, ...]
    delivery_from: int
    delivery_until: int
    available_plants: int
    tray_capacity: float
    estimated_plants: float
    stock_grade: float
    shipping_restrictions: tuple[str, ...]
    grower_cooperative: str

    @classmethod
    def read(cls, raw):
        nursery_register_row = as_object(raw, 'catalog entry')
        opens = whole(nursery_register_row.get('opens'), 'opens')
        closes = whole(nursery_register_row.get('closes'), 'closes')
        if closes <= opens:
            raise Problem('invalid_window', 'entry closes must be after opens')
        return cls(
            nursery_lot=key(nursery_register_row.get('identifier'), 'identifier'), batch_label=key(nursery_register_row.get('title'), 'title', 240),
            planting_conditions=key(nursery_register_row.get('detail'), 'detail', 3000), source=key(nursery_register_row.get('source'), 'source'),
            delivery_district=key(nursery_register_row.get('district'), 'district'), propagation_type=key(nursery_register_row.get('category'), 'category'),
            species_terms=words(nursery_register_row, 'tags'), municipal_roles=words(nursery_register_row, 'audience', ['public']),
            delivery_from=opens, delivery_until=closes, available_plants=whole(nursery_register_row.get('capacity'), 'capacity', 0, 1_000_000),
            tray_capacity=number(nursery_register_row.get(MEASURE), MEASURE), estimated_plants=number(nursery_register_row.get('fallback'), 'fallback'),
            stock_grade=number(nursery_register_row.get('quality'), 'quality', 0.0, 1.0), shipping_restrictions=words(nursery_register_row, 'flags'),
            grower_cooperative=key(nursery_register_row.get('partner', nursery_register_row.get('source')), 'partner'),
        )

    @classmethod
    def from_snapshot(cls, nursery_register_row):
        return cls(**(nursery_register_row | {field: tuple(nursery_register_row[field]) for field in ('species_terms', 'municipal_roles', 'shipping_restrictions')}))


@dataclass(frozen=True)
class NurseryInboundChange:
    row: int
    nursery_lot: str
    sequence: int
    entry: NurseryInboundEntry | None
