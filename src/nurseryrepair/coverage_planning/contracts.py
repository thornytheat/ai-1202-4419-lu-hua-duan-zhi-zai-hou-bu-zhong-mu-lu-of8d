from dataclasses import dataclass, field


@dataclass(frozen=True)
class CoveragePlanningCandidate:
    entry: object
    match: object
    feature: object

    @property
    def nursery_lot(self):
        return self.entry.nursery_lot


@dataclass(frozen=True)
class CoveragePlanningLine:
    candidate: CoveragePlanningCandidate
    quantity: int
    reason: str

    def describe(self):
        seedling_record = self.candidate.entry
        return {'identifier': seedling_record.nursery_lot, 'title': seedling_record.batch_label, 'source': seedling_record.source,
                'district': seedling_record.delivery_district, 'category': seedling_record.propagation_type, 'quantity': self.quantity,
                'reason': self.reason, 'capacity': seedling_record.available_plants, 'units': seedling_record.tray_capacity,
                'until': seedling_record.delivery_until, 'signals': self.candidate.feature.describe(),
                'retrieval': self.candidate.match.describe()}


@dataclass(frozen=True)
class CoveragePlanningDecision:
    lines: tuple[CoveragePlanningLine, ...] = ()
    status: str = 'no_match'
    reasons: dict = field(default_factory=dict)
    details: dict = field(default_factory=dict)

    def describe(self):
        return {'status': self.status, 'items': [line.describe() for line in self.lines],
                'reason_counts': self.reasons, **self.details}


@dataclass(frozen=True)
class CoveragePlanningDecisionInput:
    query: object
    demand: object
    at: int
    limit: int
    subject: str
    as_of_receipt: str
    events: tuple[dict, ...]
    control: dict
