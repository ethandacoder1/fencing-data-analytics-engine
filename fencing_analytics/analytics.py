"""Descriptive statistics: records, touches, form, and matchups.

Definitions used throughout the report:

- ``win_rate`` is wins divided by bouts. A tie is not a win, so it lowers
  the win rate exactly like a loss does. The W-L-T record is always shown
  next to it so the tie count is never hidden.
- ``indicator`` is touches scored minus touches received, the standard
  fencing tiebreaker after wins.
- ``average_margin`` is the mean per-bout touch difference, which equals
  indicator divided by bouts.
- ``strength_of_schedule`` is the mean Elo of the opponents faced,
  measured immediately before each bout and counting repeat opponents
  once per bout. See ``ratings.py`` for why pre-bout ratings are used
  and what the number does not show.
- ``form`` is the last five results in chronological order, oldest first,
  for example ``"WWLTW"``.
"""
from __future__ import annotations

from typing import TypedDict

from .models import Bout, chronological, name_key, preferred_display
from .ratings import DEFAULT_INITIAL_RATING, DEFAULT_K_FACTOR, run_elo

FORM_LENGTH = 5


class StageRecord(TypedDict):
    bouts: int
    wins: int
    losses: int
    ties: int


class AthleteStatistics(TypedDict):
    bouts: int
    wins: int
    losses: int
    ties: int
    touches_scored: int
    touches_received: int
    win_rate: float
    indicator: int
    average_margin: float
    form: str
    stage_records: dict[str, StageRecord]


class HeadToHead(TypedDict):
    athlete_a: str
    athlete_b: str
    bouts: int
    wins_a: int
    wins_b: int
    ties: int
    touches_a: int
    touches_b: int


def _display_names(bouts: list[Bout]) -> dict[str, str]:
    """Map identity key to the best display spelling seen."""
    display: dict[str, str] = {}
    for bout in bouts:
        for name in (bout.fencer_a, bout.fencer_b):
            key = name_key(name)
            display[key] = preferred_display([display[key], name]) if key in display else name
    return display


def athlete_statistics(bouts: list[Bout]) -> dict[str, AthleteStatistics]:
    """Per-athlete record, touches, indicator, form, and stage split.

    Keyed by display name with spelling variants merged. ``stage_records``
    only contains stages that appear in the data, so a file without a
    stage column produces an empty dict rather than invented splits.
    """
    display = _display_names(bouts)
    records: dict[str, dict] = {}

    def entry(key: str) -> dict:
        return records.setdefault(
            key,
            {
                "bouts": 0, "wins": 0, "losses": 0, "ties": 0,
                "touches_scored": 0, "touches_received": 0,
                "results": [], "stage_records": {},
            },
        )

    # Chronological order so the form string reads oldest to newest.
    for bout in chronological(bouts):
        for name, scored, received in (
            (bout.fencer_a, bout.score_a, bout.score_b),
            (bout.fencer_b, bout.score_b, bout.score_a),
        ):
            record = entry(name_key(name))
            record["bouts"] += 1
            record["touches_scored"] += scored
            record["touches_received"] += received
            result = bout.result_for(name)
            record["results"].append(result)
            record[{"W": "wins", "L": "losses", "T": "ties"}[result]] += 1
            if bout.stage:
                stage = record["stage_records"].setdefault(
                    bout.stage, {"bouts": 0, "wins": 0, "losses": 0, "ties": 0}
                )
                stage["bouts"] += 1
                stage[{"W": "wins", "L": "losses", "T": "ties"}[result]] += 1

    statistics: dict[str, AthleteStatistics] = {}
    for key, record in records.items():
        statistics[display[key]] = AthleteStatistics(
            bouts=record["bouts"],
            wins=record["wins"],
            losses=record["losses"],
            ties=record["ties"],
            touches_scored=record["touches_scored"],
            touches_received=record["touches_received"],
            win_rate=round(record["wins"] / record["bouts"], 4),
            indicator=record["touches_scored"] - record["touches_received"],
            average_margin=round(
                (record["touches_scored"] - record["touches_received"]) / record["bouts"], 2
            ),
            form="".join(record["results"][-FORM_LENGTH:]),
            stage_records=record["stage_records"],
        )
    return statistics


def strength_of_schedule(
    bouts: list[Bout],
    initial: float = DEFAULT_INITIAL_RATING,
    k_factor: float = DEFAULT_K_FACTOR,
) -> dict[str, float]:
    """Mean pre-bout Elo of opponents faced, per athlete, per bout.

    For each bout, an athlete is credited with the opponent's rating
    immediately before that bout (the initial rating for an opponent's
    first bout). Repeat opponents count once per bout faced. Values are
    rounded to one decimal. The same ``initial`` and ``k_factor`` as the
    ratings being compared should be passed, since the schedule is
    measured on that rating scale.
    """
    return run_elo(bouts, initial=initial, k_factor=k_factor).strength_of_schedule


def head_to_head(bouts: list[Bout]) -> list[HeadToHead]:
    """Record for every pair of athletes who fenced each other.

    ``athlete_a`` is the alphabetically first display name so each pair
    has one stable orientation regardless of row order. Sorted by most
    bouts first, then by names, so output is deterministic.
    """
    display = _display_names(bouts)
    pairs: dict[tuple[str, str], dict] = {}
    for bout in bouts:
        key_a, key_b = name_key(bout.fencer_a), name_key(bout.fencer_b)
        # Orient the pair alphabetically by display name.
        if display[key_a] <= display[key_b]:
            first, second = key_a, key_b
            score_first, score_second = bout.score_a, bout.score_b
        else:
            first, second = key_b, key_a
            score_first, score_second = bout.score_b, bout.score_a
        pair = pairs.setdefault(
            (first, second),
            {"bouts": 0, "wins_a": 0, "wins_b": 0, "ties": 0,
             "touches_a": 0, "touches_b": 0},
        )
        pair["bouts"] += 1
        pair["touches_a"] += score_first
        pair["touches_b"] += score_second
        if score_first > score_second:
            pair["wins_a"] += 1
        elif score_second > score_first:
            pair["wins_b"] += 1
        else:
            pair["ties"] += 1

    matchups = [
        HeadToHead(
            athlete_a=display[first],
            athlete_b=display[second],
            bouts=pair["bouts"],
            wins_a=pair["wins_a"],
            wins_b=pair["wins_b"],
            ties=pair["ties"],
            touches_a=pair["touches_a"],
            touches_b=pair["touches_b"],
        )
        for (first, second), pair in pairs.items()
    ]
    matchups.sort(key=lambda m: (-m["bouts"], m["athlete_a"], m["athlete_b"]))
    return matchups
