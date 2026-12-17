"""Sequential Elo ratings.

Model, in one paragraph: every athlete starts at the same initial rating
(1500 by default). Before each bout, the expected score for athlete A is
``1 / (1 + 10 ** ((Rb - Ra) / 400))``, so a 400-point advantage means A
is expected to score about 0.91 of the time. After the bout, A's rating
moves by ``K * (actual - expected)`` where actual is 1 for a win, 0.5 for
a tie, and 0 for a loss. B moves by the exact opposite amount, so the
system is zero-sum: points are transferred, never created. Beating a
stronger opponent gains more than beating a weaker one, and losing to a
weaker opponent costs more than losing to a stronger one.

Strength of schedule is computed from the same pass: for each bout, an
athlete is credited with the opponent's rating immediately before that
bout (the initial rating if it is the opponent's first bout), and the
reported value is the mean over all bouts faced, counting repeat
opponents once per bout. Using pre-bout ratings means the measure does
not include the result of the bout itself or anything after it. It is
still descriptive, not predictive: early opponents are all near the
initial rating because nobody has a track record yet, and the number
depends on bout order within a day.

Limitations: this is the classic simple Elo. It ignores the score margin
(15-0 and 15-14 count the same), event strength, and how uncertain a
rating is after few bouts (Glicko-2 models that with rating deviation).
Ratings are also order-sensitive by design, which is why bouts are
processed chronologically and the order is documented.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from statistics import mean
from typing import TypedDict

from .models import Bout, chronological, name_key, preferred_display

DEFAULT_INITIAL_RATING = 1500.0
DEFAULT_K_FACTOR = 32.0

# Parameter limits. Real Elo systems use initial ratings in the hundreds
# or thousands and K factors between about 10 and 40. The limits below
# are far outside any real use; they exist so an absurd parameter (a K
# factor of 1e308, say) is a clean validation error instead of ratings
# that overflow to infinity and then leak into JSON as invalid numbers.
MAX_INITIAL_RATING = 1_000_000.0
MAX_K_FACTOR = 1_000_000.0


class RatingPoint(TypedDict):
    """One athlete's rating after one bout."""

    date: str | None
    opponent: str
    result: str  # "W", "L", or "T"
    elo_after: float


@dataclass(frozen=True)
class EloRun:
    """Everything one pass over the bouts produces.

    ``history`` and ``strength_of_schedule`` are rounded to one decimal
    for display. ``final_ratings`` is unrounded, so ranking by it never
    lets display rounding reorder athletes. All three are keyed by
    display name, with spelling variants merged.
    """

    history: dict[str, list[RatingPoint]]
    final_ratings: dict[str, float]
    strength_of_schedule: dict[str, float]


def _validate_number(value: float, label: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{label} must be a number, got {value!r}")
    try:
        number = float(value)
    except OverflowError:
        raise ValueError(f"{label} is outside the supported numeric range") from None
    if not math.isfinite(number):
        raise ValueError(f"{label} must be finite, got {value!r}")
    return number


def _validate_parameters(initial: float, k_factor: float) -> tuple[float, float]:
    initial = _validate_number(initial, "initial rating")
    k_factor = _validate_number(k_factor, "K factor")
    if abs(initial) > MAX_INITIAL_RATING:
        raise ValueError(
            f"initial rating must be between {-MAX_INITIAL_RATING:,.0f} and "
            f"{MAX_INITIAL_RATING:,.0f}, got {initial:g}"
        )
    if k_factor <= 0 or k_factor > MAX_K_FACTOR:
        raise ValueError(
            f"K factor must be greater than 0 and at most {MAX_K_FACTOR:,.0f}, "
            f"got {k_factor:g}"
        )
    return initial, k_factor


def _finite_rating(value: float, name: str) -> float:
    """Return ``value`` if finite, else raise a clean ``ValueError``.

    Checked after every update. The parameter limits make overflow
    unreachable in realistic use, but a rating must never become
    infinite or NaN silently: it would poison every later expected
    score and produce invalid JSON.
    """
    if not math.isfinite(value):
        raise ValueError(
            f"rating for {name} became non-finite; "
            "reduce the K factor or initial rating"
        )
    return value


def _round1(value: float) -> float:
    """Round to one decimal for display, normalizing -0.0 to 0.0."""
    return round(value, 1) + 0.0


def expected_score(rating: float, opponent_rating: float) -> float:
    """Expected score (0 to 1) for a fencer rated ``rating``.

    Written in a numerically stable form so an extreme rating gap
    returns a value near 0 or 1 instead of overflowing ``10 ** x``.
    Both ratings must be finite numbers.
    """
    rating = _validate_number(rating, "rating")
    opponent_rating = _validate_number(opponent_rating, "opponent rating")
    exponent = (opponent_rating - rating) / 400.0
    if exponent >= 0:
        scaled = 10.0 ** (-exponent)
        return scaled / (1.0 + scaled)
    return 1.0 / (1.0 + 10.0 ** exponent)


def run_elo(
    bouts: list[Bout],
    initial: float = DEFAULT_INITIAL_RATING,
    k_factor: float = DEFAULT_K_FACTOR,
) -> EloRun:
    """Run sequential Elo over the bouts in chronological order.

    Internal ratings are kept unrounded; only the reported history and
    strength-of-schedule values are rounded to one decimal, so rounding
    never compounds.
    """
    initial, k_factor = _validate_parameters(initial, k_factor)
    display: dict[str, str] = {}
    for bout in bouts:
        for name in (bout.fencer_a, bout.fencer_b):
            key = name_key(name)
            display[key] = preferred_display([display[key], name]) if key in display else name

    ratings: dict[str, float] = {}
    history: dict[str, list[RatingPoint]] = {name: [] for name in display.values()}
    opponent_ratings: dict[str, list[float]] = {key: [] for key in display}
    for bout in chronological(bouts):
        key_a, key_b = name_key(bout.fencer_a), name_key(bout.fencer_b)
        rating_a = ratings.setdefault(key_a, initial)
        rating_b = ratings.setdefault(key_b, initial)
        # Pre-bout opponent ratings, recorded before the update so the
        # bout's own result cannot inflate or deflate the schedule.
        opponent_ratings[key_a].append(rating_b)
        opponent_ratings[key_b].append(rating_a)
        expected_a = expected_score(rating_a, rating_b)
        result_a = bout.result_for(bout.fencer_a)
        actual_a = {"W": 1.0, "T": 0.5, "L": 0.0}[result_a]
        change = _finite_rating(k_factor * (actual_a - expected_a), display[key_a])
        ratings[key_a] = _finite_rating(rating_a + change, display[key_a])
        # Zero-sum by construction: B moves by the exact opposite.
        ratings[key_b] = _finite_rating(rating_b - change, display[key_b])
        history[display[key_a]].append(
            RatingPoint(
                date=bout.date.isoformat() if bout.date else None,
                opponent=display[key_b],
                result=result_a,
                elo_after=_round1(ratings[key_a]),
            )
        )
        history[display[key_b]].append(
            RatingPoint(
                date=bout.date.isoformat() if bout.date else None,
                opponent=display[key_a],
                result=bout.result_for(bout.fencer_b),
                elo_after=_round1(ratings[key_b]),
            )
        )
    return EloRun(
        history=history,
        final_ratings={display[key]: ratings[key] for key in display},
        strength_of_schedule={
            display[key]: _round1(mean(values))
            for key, values in opponent_ratings.items()
            if values
        },
    )


def elo_history(
    bouts: list[Bout],
    initial: float = DEFAULT_INITIAL_RATING,
    k_factor: float = DEFAULT_K_FACTOR,
) -> dict[str, list[RatingPoint]]:
    """Rating after every bout, per athlete, in chronological order.

    Athletes are keyed by display name, with spelling variants merged.
    ``elo_after`` values are rounded to one decimal for display.
    """
    return run_elo(bouts, initial=initial, k_factor=k_factor).history


def elo_ratings(
    bouts: list[Bout],
    initial: float = DEFAULT_INITIAL_RATING,
    k_factor: float = DEFAULT_K_FACTOR,
) -> dict[str, float]:
    """Final Elo rating per athlete, rounded to one decimal.

    The rating total is mathematically conserved, subject to floating-point
    precision. The rounded values returned here introduce further rounding error.
    """
    run = run_elo(bouts, initial=initial, k_factor=k_factor)
    return {name: _round1(rating) for name, rating in run.final_ratings.items()}
