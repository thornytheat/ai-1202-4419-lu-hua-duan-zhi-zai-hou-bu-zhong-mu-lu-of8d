from dataclasses import dataclass
import unicodedata

from ..storage import Problem, key, whole


def fold(text):
    return unicodedata.normalize('NFKC', text).casefold()


@dataclass(frozen=True)
class PlantingIntentLexeme:
    text: str
    start: int
    end: int


@dataclass(frozen=True)
class PlantingIntentAlias:
    source: str
    target: str
    priority: int
    scope: str

    @classmethod
    def read(cls, supply_sheet_form):
        if not isinstance(supply_sheet_form, dict):
            raise Problem('invalid_alias', 'alias entries must be objects')
        source = ' '.join(fold(key(supply_sheet_form.get('source'), 'source')).split())
        tray_size_target = ' '.join(fold(key(supply_sheet_form.get('target'), 'target')).split())
        if source == tray_size_target:
            raise Problem('identity_alias', source)
        priority = whole(supply_sheet_form.get('priority', 0), 'priority', 0, 999)
        scope = key(supply_sheet_form.get('scope', '*'), 'scope')
        return cls(source, tray_size_target, priority, scope)


@dataclass(frozen=True)
class PlantingIntentInquiry:
    text: str
    terms: tuple[str, ...]
    context_terms: tuple[str, ...]
    anchors: tuple[str, ...]
    excluded: tuple[str, ...]
    replacements: tuple[tuple[int, int, str], ...]
    edition: dict
    continuation: bool = False
