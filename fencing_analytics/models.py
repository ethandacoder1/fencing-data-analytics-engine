"""Data model for a single fencing bout.

This module owns the invariants every other module relies on: names are
cleaned, scores are sane integers, nobody fences themselves, and the
optional weapon and stage fields use a small controlled vocabulary.
Validating in ``Bout.__post_init__`` means hand-built bouts in library code
get exactly the same checks as rows parsed from CSV.

One ``Bout`` is one completed individual bout, recorded with the final
score. A team match is not a bout: expand it into its individual bouts
first, and do not enter cumulative team relay totals (which run to 45)
as a single row. The winner is whoever has the higher score, so a bout
stopped early by injury or withdrawal is recorded by its score at the
stoppage, and a tie decided by priority but recorded with equal scores
counts as a draw. The data carries no separate outcome field, so those
cases cannot be told apart from ordinary results.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from datetime import date, datetime

# Hard sanity bound only. Pool bouts are normally fenced to 5 touches and
# tableau (direct elimination) bouts to 15, but variants exist (10-touch
# elimination, youth and veteran targets, bouts ended early by time or
# injury), so scores above the usual target are kept and flagged with a
# warning in the report instead of rejected. A score above 99 in one row
# is not a fencing format at all, so it is rejected as a data entry error.
MAX_SCORE = 99
MAX_NAME_LENGTH = 100

# Usual winning targets, used for the unusual-score warnings.
POOL_TARGET = 5
TABLEAU_TARGET = 15

WEAPONS = ("epee", "foil", "sabre")
_WEAPON_ALIASES = {
    "epee": "epee",
    "épée": "epee",
    "epeé": "epee",
    "foil": "foil",
    "sabre": "sabre",
    "saber": "sabre",
}

STAGES = ("pool", "tableau")
_STAGE_ALIASES = {
    "pool": "pool",
    "pools": "pool",
    "tableau": "tableau",
    "de": "tableau",
    "direct elimination": "tableau",
    "direct-elimination": "tableau",
    "elimination": "tableau",
    "knockout": "tableau",
}


class BoutDataError(ValueError):
    """Raised when bout data cannot be parsed.

    Carries every row error found, not just the first, so one bad export
    can be fixed in a single pass instead of one error at a time.
    Structural CSV errors (malformed quoting, a broken header) abort
    parsing instead, because row boundaries after them cannot be trusted;
    any row errors collected before the structural error are included.
    """

    def __init__(self, errors: list[str]):
        self.errors = list(errors)
        super().__init__("; ".join(self.errors))


def _reject_control_characters(text: str, column: str) -> None:
    # Whitespace control characters (tab, newline) are already collapsed
    # by split() before this runs. Anything left, such as a NUL byte
    # from a binary file read as text, is not part of a real name or
    # event and would leak into reports and JSON.
    if any(unicodedata.category(char) == "Cc" for char in text):
        raise ValueError(f"{column} contains control characters, got {text!r}")


def clean_name(value: str) -> str:
    """Collapse whitespace and normalize casing for display.

    A name typed entirely in upper or lower case (``"ALEX  RIVERS"`` or
    ``"alex rivers"``) is title-cased. A name with deliberate mixed case
    (``"McDonald"``, ``"van der Berg"``) is preserved as typed, because
    blind title-casing would flatten it to ``"Mcdonald"``.

    The result is NFC-normalized, so a name typed with a precomposed
    accented letter and the same name typed with a combining accent
    display identically. Accents are never stripped: ``"Jose"`` and
    ``"José"`` stay different names.
    """
    if not isinstance(value, str):
        raise ValueError(f"name must be a string, got {value!r}")
    collapsed = unicodedata.normalize("NFC", " ".join(value.split()))
    _reject_control_characters(collapsed, "name")
    if collapsed.isupper() or collapsed.islower():
        return unicodedata.normalize("NFC", collapsed.title())
    return collapsed


def name_key(value: str) -> str:
    """Identity key for an athlete: cleaned name, case-folded, NFC.

    Statistics and ratings group by this key, so ``"McDonald"``,
    ``"MCDONALD"``, and ``" mcdonald "`` are one athlete even if the
    display spelling differs between rows. NFC normalization after
    case-folding makes precomposed and combining-accent spellings of the
    same name (for example the two ways to type ``"José"``) one athlete
    too, without removing the accent.
    """
    return unicodedata.normalize("NFC", clean_name(value).casefold())


def _optional_text(value: str | None, column: str) -> str:
    """Shared policy for optional text fields.

    ``None`` and blank strings both mean "not recorded" and become
    ``""``. Anything that is not a string or ``None`` is an error rather
    than being silently stringified, so ``weapon=123`` or
    ``event=["Open"]`` cannot slip into the data as ``"123"`` or
    ``"['Open']"``.
    """
    if value is None:
        return ""
    if not isinstance(value, str):
        raise ValueError(f"{column} must be a string or None, got {value!r}")
    text = unicodedata.normalize("NFC", " ".join(value.split()))
    _reject_control_characters(text, column)
    return text


def normalize_weapon(value: str | None) -> str:
    """Return the canonical weapon name, or ``""`` when not recorded.

    Raises ``ValueError`` for anything that is not one of the three
    fencing weapons (common spellings such as ``saber`` and ``épée``
    are accepted and canonicalized) or not a string/``None``.
    """
    text = _optional_text(value, "weapon").casefold()
    if not text:
        return ""
    try:
        return _WEAPON_ALIASES[text]
    except KeyError:
        raise ValueError(
            f"weapon must be one of {', '.join(WEAPONS)}, got {value!r}"
        ) from None


def normalize_stage(value: str | None) -> str:
    """Return ``"pool"``, ``"tableau"``, or ``""`` when not recorded.

    Direct-elimination spellings (``DE``, ``knockout``, ...) all map to
    ``tableau``. Anything else, including non-string values other than
    ``None``, raises ``ValueError``.
    """
    text = _optional_text(value, "stage").casefold()
    if not text:
        return ""
    try:
        return _STAGE_ALIASES[text]
    except KeyError:
        raise ValueError(
            f"stage must be pool or tableau, got {value!r}"
        ) from None


def normalize_event(value: str | None) -> str:
    """Return the event name with whitespace collapsed, or ``""``.

    ``None`` means not recorded. Non-string values raise ``ValueError``
    instead of being stringified.
    """
    return _optional_text(value, "event")


def _validate_score(value: int, column: str) -> None:
    # bool is a subclass of int, so True would otherwise pass as score 1.
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{column} must be an integer, got {value!r}")
    if not 0 <= value <= MAX_SCORE:
        raise ValueError(f"{column} must be between 0 and {MAX_SCORE}, got {value}")


@dataclass(frozen=True)
class Bout:
    """One completed bout between two fencers. Immutable, self-validating.

    Required fields (``fencer_a``, ``fencer_b``, ``score_a``, ``score_b``)
    must be the right type: names are strings, scores are integers (not
    bools, floats, or numeric strings). Optional fields accept ``None``
    for "not recorded": ``date`` stays ``None``, and ``weapon``, ``event``,
    and ``stage`` become ``""``. Other types raise ``ValueError``.
    """

    fencer_a: str
    fencer_b: str
    score_a: int
    score_b: int
    date: date | None = None
    weapon: str | None = ""
    event: str | None = ""
    stage: str | None = ""

    def __post_init__(self) -> None:
        for column in ("fencer_a", "fencer_b"):
            raw = getattr(self, column)
            if not isinstance(raw, str):
                raise ValueError(f"{column} must be a string, got {raw!r}")
            cleaned = clean_name(raw)
            if not cleaned:
                raise ValueError(f"{column} must not be empty")
            if len(cleaned) > MAX_NAME_LENGTH:
                raise ValueError(f"{column} is longer than {MAX_NAME_LENGTH} characters")
            object.__setattr__(self, column, cleaned)
        if name_key(self.fencer_a) == name_key(self.fencer_b):
            raise ValueError(f"a fencer cannot fence themselves ({self.fencer_a})")
        _validate_score(self.score_a, "score_a")
        _validate_score(self.score_b, "score_b")
        # datetime is a subclass of date; a timestamp is not a bout date.
        if self.date is not None and (
            isinstance(self.date, datetime) or not isinstance(self.date, date)
        ):
            raise ValueError(f"date must be a datetime.date or None, got {self.date!r}")
        object.__setattr__(self, "weapon", normalize_weapon(self.weapon))
        object.__setattr__(self, "stage", normalize_stage(self.stage))
        object.__setattr__(self, "event", normalize_event(self.event))

    @property
    def winner(self) -> str | None:
        """Winning fencer's display name, or ``None`` for a tie.

        Ties should not occur under modern pool rules (priority decides),
        but real exports contain them, so they are treated as draws
        rather than rejected.
        """
        if self.score_a > self.score_b:
            return self.fencer_a
        if self.score_b > self.score_a:
            return self.fencer_b
        return None

    def result_for(self, name: str) -> str:
        """``"W"``, ``"L"``, or ``"T"`` from the named fencer's perspective."""
        if name_key(name) == name_key(self.fencer_a):
            scored, received = self.score_a, self.score_b
        elif name_key(name) == name_key(self.fencer_b):
            scored, received = self.score_b, self.score_a
        else:
            raise ValueError(f"{name!r} did not fence in this bout")
        if scored > received:
            return "W"
        if scored < received:
            return "L"
        return "T"


def chronological(bouts: list[Bout]) -> list[Bout]:
    """Bouts in date order, keeping input order within a date.

    Python's sort is stable, so bouts sharing a date (or with no date)
    keep their input order and every result is deterministic for a given
    file. Undated bouts sort before dated ones; the report warns when a
    file mixes the two, because that ordering is an assumption.
    """
    return sorted(bouts, key=lambda bout: bout.date or date.min)


_INTERNAL_CAPITAL = re.compile(r"[a-z][A-Z]")


def preferred_display(names: list[str]) -> str:
    """Pick the best display spelling among variants of one athlete.

    A spelling with an internal capital (``McDonald``) carries information
    that a flattened one (``Mcdonald``) lost, so it wins regardless of row
    order. Otherwise the first spelling seen wins.
    """
    for name in names:
        if _INTERNAL_CAPITAL.search(name):
            return name
    return names[0]
