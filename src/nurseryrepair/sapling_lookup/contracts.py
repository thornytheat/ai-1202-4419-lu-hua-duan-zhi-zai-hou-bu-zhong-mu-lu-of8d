from dataclasses import dataclass, field
from math import isfinite


@dataclass(frozen=True)
class SaplingLookupMatch:
    nursery_lot: str
    strengths: tuple[tuple[str, float], ...]
    relevance: float
    coverage: float

    def describe(self):
        return {'relevance': round(self.relevance, 8), 'coverage': round(self.coverage, 6),
                'channels': {seedling_name: round(available_stock_value, 6) for seedling_name, available_stock_value in self.strengths}}


@dataclass(frozen=True)
class SaplingLookupRetrieval:
    matches: tuple[SaplingLookupMatch, ...]
    context_key: str
    channels: dict[str, int]
    reason: str | None
    diagnostics: dict = field(default_factory=dict)


def valid_scores(scores, tray_size_permitted):
    return {seedling_reference: available_stock_value for seedling_reference, available_stock_value in scores.items() if seedling_reference in tray_size_permitted
            and isfinite(available_stock_value) and available_stock_value > 0}
