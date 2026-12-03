from dataclasses import dataclass

from ..storage import Problem, as_object, key, many, number, whole


@dataclass(frozen=True)
class SiteSuitabilityGate:
    selector: str
    subject: str
    kind: str
    delivery_from: int
    delivery_until: int
    reason: str

    @classmethod
    def read(cls, raw):
        nursery_register_row = as_object(raw, 'restriction')
        selector = nursery_register_row.get('selector')
        kind = nursery_register_row.get('kind')
        if selector not in ('identifier', 'source', 'district', 'category', 'audience'):
            raise Problem('unknown_selector', 'restriction selector is not recognized')
        if (kind not in ('suspend', 'allow') or (selector == 'audience') != (kind == 'allow')):
            raise Problem('unknown_rule', 'allow rules require audience and suspension requires a catalog selector')
        opens = whole(nursery_register_row.get('opens'), 'opens')
        closes = whole(nursery_register_row.get('closes'), 'closes')
        if opens >= closes:
            raise Problem('invalid_window', 'restriction must have a positive interval')
        return cls(selector, key(nursery_register_row.get('subject'), 'subject'), kind, opens, closes,
                   key(nursery_register_row.get('reason'), 'reason'))


@dataclass(frozen=True)
class SiteSuitabilityDemand:
    delivery_district: str | None
    propagation_type: str | None
    amount: int
    tray_capacity: float | None
    actor: str

    @classmethod
    def read(cls, raw, allocator):
        district = key(raw['district'], 'district') if 'district' in raw else None
        category = key(raw['category'], 'category') if 'category' in raw else None
        amount = whole(raw.get('amount', 1), 'amount', 1, 100_000)
        measure = number(raw['units'], 'units') if 'units' in raw else None
        return cls(district, category, amount, measure, allocator)


@dataclass(frozen=True)
class SiteSuitabilityReview:
    accepted: tuple
    reasons: dict[str, int]
    edition: dict
