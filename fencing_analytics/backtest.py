"""Chronological (walk-forward) backtesting of the Elo ratings.

The question this module answers is narrow: if the ratings had been run
live, bout by bout, how good would each pre-bout prediction have been?
It does not answer whether Elo predicts real fencing. That needs real,
held-out historical bouts, which this repository does not contain; the
sample data is fictional and the simulation in ``experiments/`` is
synthetic. See the README backtesting section for what a real backtest
would require.

Method, in order, for each bout in chronological order (date order,
input order within a date, the same order ``ratings.py`` uses):

1. Predict. Fencer A is whoever is listed in the ``fencer_a`` column.
   The prediction is A's Elo expected score from the ratings as they
   stand *before* this bout: ``expected_score(rating_a, rating_b)``.
   An athlete who has not fenced yet starts at the initial rating.
2. Score the prediction against the actual outcome from A's
   perspective: 1 if A won, 0.5 for a draw (equal scores), 0 if A lost.
   The A/B listing is arbitrary, but the metrics are symmetric:
   swapping the two columns turns the prediction ``p`` into ``1 - p``
   and the outcome ``y`` into ``1 - y``, which leaves every metric
   below unchanged.
3. Update both ratings with the usual Elo rule, then move on. The
   update happens strictly after scoring, so a bout's own result can
   never leak into its own prediction, and no future bout can affect
   an earlier prediction. This predict, score, update loop is what
   "walk-forward" means here.

An optional ``warmup`` count runs the first N chronological bouts
through the rating updates without scoring them, so early predictions
made with no track record (everyone at the initial rating) do not
dilute the metrics. Warmup bouts are still only past data when scoring
starts, so this is not leakage. Choose the warmup before looking at
the results; picking it afterwards to flatter the metrics would be
tuning on the test set.

Metrics (all computed over the scored bouts only):

- **Brier score**: mean of ``(p - y) ** 2``. Lower is better. A coin
  flip prediction of 0.5 scores 0.25 on decisive bouts and 0 on draws.
- **Log loss**: mean of ``-(y * log(p) + (1 - y) * log(1 - p))`` with
  natural logarithms. Lower is better, and confident wrong predictions
  are punished heavily. Before taking logarithms, ``p`` is clipped to
  ``[1e-15, 1 - 1e-15]`` (see ``LOG_LOSS_EPSILON``), because an extreme
  rating gap can make the expected score exactly 0.0 or 1.0 in floating
  point and ``log(0)`` is undefined. Clipping caps the penalty for one
  bout at about 34.5 instead of infinity. The Brier score and accuracy
  use the unclipped prediction.
- **Accuracy**: 1 when the favorite (the fencer with ``p`` on their
  side of 0.5) wins, 0 when the favorite loses, and 0.5 credit for a
  draw or when there is no favorite (``p`` exactly 0.5, which happens
  whenever the pre-bout ratings are equal). Half credit is a stated
  convention, chosen so the coin flip baseline scores exactly 0.5 and
  every bout counts. It is not a claim that a draw is "half a correct
  prediction" in any deeper sense.

Baselines, scored on exactly the same bouts:

- **Coin flip**: predict 0.5 for every bout.
- **Expanding base rate**: predict A's historical mean outcome over
  all earlier bouts, with one pseudo-win and one pseudo-loss added
  (``(sum + 1) / (count + 2)``) so the prediction starts at 0.5 and is
  never exactly 0 or 1 after a few bouts. Because the A/B column order
  is arbitrary, this baseline mostly detects listing bias (for example
  a scoresheet that tends to list the winner first), not fencing
  skill. It is included so that kind of bias cannot be mistaken for
  rating skill. Using the mean over the whole file instead would leak
  future outcomes into earlier predictions, so it is not offered.

Calibration buckets group scored predictions into ten fixed ranges
(0.0 to under 0.1, 0.1 to under 0.2, and so on, with 1.0 included in
the last bucket) and compare the mean prediction with the mean actual
outcome in each. A calibrated model has the two means close in every
bucket with enough bouts: predictions near 0.7 should come true about
70 percent of the time. Small buckets are noisy and prove little.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from statistics import mean
from typing import Any, Iterable

from .models import Bout, chronological, name_key
# Internal reuse, so backtest ratings obey exactly the same parameter
# limits and finiteness checks as the report ratings.
from .ratings import (
    DEFAULT_INITIAL_RATING,
    DEFAULT_K_FACTOR,
    _finite_rating,
    _validate_parameters,
    expected_score,
)

# Predictions are clipped to [EPSILON, 1 - EPSILON] for log loss only.
LOG_LOSS_EPSILON = 1e-15

CALIBRATION_BUCKET_COUNT = 10


@dataclass(frozen=True)
class Prediction:
    """One bout's pre-bout prediction and what actually happened.

    ``predicted`` is fencer A's expected score before the bout and
    ``actual`` is 1.0, 0.5, or 0.0 from A's perspective.
    ``base_rate_predicted`` is the expanding base rate baseline's
    prediction for the same bout. ``scored`` is False for warmup
    bouts, which update the ratings but are excluded from metrics.
    """

    date: str | None
    fencer_a: str
    fencer_b: str
    rating_a_before: float
    rating_b_before: float
    predicted: float
    base_rate_predicted: float
    actual: float
    scored: bool


@dataclass(frozen=True)
class Metrics:
    """Summary scores over a set of predictions.

    The three scores are ``None`` when ``count`` is 0, because a mean
    over no bouts is undefined rather than 0.
    """

    count: int
    brier_score: float | None
    log_loss: float | None
    accuracy: float | None


@dataclass(frozen=True)
class CalibrationBucket:
    """Predictions in one range, with mean prediction vs mean outcome.

    The bucket covers ``lower`` up to but not including ``upper``,
    except the last bucket, which also includes 1.0. The means are
    ``None`` when the bucket is empty.
    """

    lower: float
    upper: float
    count: int
    mean_predicted: float | None
    mean_actual: float | None


@dataclass(frozen=True)
class BacktestResult:
    """Everything one walk-forward pass produces."""

    bout_count: int
    scored_count: int
    warmup: int
    draw_count: int  # Draws among scored bouts.
    no_favorite_count: int  # Scored bouts with prediction exactly 0.5.
    initial_rating: float
    k_factor: float
    elo: Metrics
    coin_flip: Metrics
    base_rate: Metrics
    calibration: list[CalibrationBucket]
    predictions: list[Prediction]


def _validate_pair(predicted: float, actual: float) -> tuple[float, float]:
    for label, value in (("predicted", predicted), ("actual", actual)):
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError(f"{label} must be a number, got {value!r}")
        if not math.isfinite(value) or not 0.0 <= value <= 1.0:
            raise ValueError(f"{label} must be between 0 and 1, got {value!r}")
    return float(predicted), float(actual)


def _accuracy_credit(predicted: float, actual: float) -> float:
    """1 if the favorite won, 0 if it lost, 0.5 for a draw or no favorite."""
    if predicted == 0.5 or actual == 0.5:
        return 0.5
    favorite_won = (predicted > 0.5) == (actual == 1.0)
    return 1.0 if favorite_won else 0.0


def score_predictions(pairs: Iterable[tuple[float, float]]) -> Metrics:
    """Brier score, log loss, and accuracy for (predicted, actual) pairs.

    ``predicted`` is an expected score between 0 and 1 and ``actual``
    is 1, 0.5, or 0 (any value in between is accepted and scored by
    the same formulas). Log loss clips predictions to
    ``[LOG_LOSS_EPSILON, 1 - LOG_LOSS_EPSILON]``; see the module
    docstring. An empty input returns a count of 0 and ``None`` scores.
    """
    checked = [_validate_pair(predicted, actual) for predicted, actual in pairs]
    if not checked:
        return Metrics(count=0, brier_score=None, log_loss=None, accuracy=None)
    brier = mean((predicted - actual) ** 2 for predicted, actual in checked)

    def clipped_log_loss(predicted: float, actual: float) -> float:
        clipped = min(max(predicted, LOG_LOSS_EPSILON), 1.0 - LOG_LOSS_EPSILON)
        return -(
            actual * math.log(clipped)
            + (1.0 - actual) * math.log(1.0 - clipped)
        )

    log_loss = mean(clipped_log_loss(p, y) for p, y in checked)
    accuracy = mean(
        _accuracy_credit(predicted, actual) for predicted, actual in checked
    )
    return Metrics(
        count=len(checked), brier_score=brier, log_loss=log_loss, accuracy=accuracy
    )


def calibration_buckets(
    pairs: Iterable[tuple[float, float]],
    bucket_count: int = CALIBRATION_BUCKET_COUNT,
) -> list[CalibrationBucket]:
    """Group (predicted, actual) pairs into equal-width calibration buckets.

    Bucket ``i`` covers predictions from ``i / bucket_count`` up to but
    not including ``(i + 1) / bucket_count``; a prediction of exactly
    1.0 falls in the last bucket. Empty buckets are returned with a
    count of 0 and ``None`` means, so the shape is always the same.
    """
    if isinstance(bucket_count, bool) or not isinstance(bucket_count, int):
        raise ValueError(f"bucket_count must be an integer, got {bucket_count!r}")
    if bucket_count < 1:
        raise ValueError(f"bucket_count must be at least 1, got {bucket_count}")
    grouped: list[list[tuple[float, float]]] = [[] for _ in range(bucket_count)]
    for predicted, actual in pairs:
        predicted, actual = _validate_pair(predicted, actual)
        index = min(int(predicted * bucket_count), bucket_count - 1)
        grouped[index].append((predicted, actual))
    buckets = []
    for index, group in enumerate(grouped):
        buckets.append(
            CalibrationBucket(
                lower=index / bucket_count,
                upper=(index + 1) / bucket_count,
                count=len(group),
                mean_predicted=mean(p for p, _ in group) if group else None,
                mean_actual=mean(y for _, y in group) if group else None,
            )
        )
    return buckets


def _actual_for_a(bout: Bout) -> float:
    if bout.score_a > bout.score_b:
        return 1.0
    if bout.score_a < bout.score_b:
        return 0.0
    return 0.5


def backtest_bouts(
    bouts: list[Bout],
    initial: float = DEFAULT_INITIAL_RATING,
    k_factor: float = DEFAULT_K_FACTOR,
    warmup: int = 0,
) -> BacktestResult:
    """Walk-forward backtest: predict each bout, score it, then update.

    Bouts are processed in chronological order (date order, input order
    within a date). The first ``warmup`` chronological bouts update the
    ratings but are not scored; at least one bout must remain to score.
    Rating parameters obey the same limits as ``ratings.run_elo``.
    """
    initial, k_factor = _validate_parameters(initial, k_factor)
    if isinstance(warmup, bool) or not isinstance(warmup, int):
        raise ValueError(f"warmup must be an integer, got {warmup!r}")
    if warmup < 0:
        raise ValueError(f"warmup must be at least 0, got {warmup}")
    if not bouts:
        raise ValueError("backtest needs at least one bout")
    if warmup >= len(bouts):
        raise ValueError(
            f"warmup of {warmup} leaves no bouts to score "
            f"out of {len(bouts)}; reduce the warmup"
        )

    ratings: dict[str, float] = {}
    predictions: list[Prediction] = []
    # Running total of past outcomes, for the expanding base rate. It is
    # updated after scoring, like the ratings, so it never sees the
    # current bout.
    past_actual_total = 0.0
    for index, bout in enumerate(chronological(bouts)):
        key_a, key_b = name_key(bout.fencer_a), name_key(bout.fencer_b)
        rating_a = ratings.setdefault(key_a, initial)
        rating_b = ratings.setdefault(key_b, initial)
        # Step 1 and 2: predict from pre-bout ratings, then look at the
        # outcome. Nothing below this line may feed back into the
        # prediction recorded here.
        predicted = expected_score(rating_a, rating_b)
        actual = _actual_for_a(bout)
        predictions.append(
            Prediction(
                date=bout.date.isoformat() if bout.date else None,
                fencer_a=bout.fencer_a,
                fencer_b=bout.fencer_b,
                rating_a_before=rating_a,
                rating_b_before=rating_b,
                predicted=predicted,
                base_rate_predicted=(past_actual_total + 1.0) / (index + 2.0),
                actual=actual,
                scored=index >= warmup,
            )
        )
        # Step 3: only now update the ratings and the base rate total.
        change = _finite_rating(k_factor * (actual - predicted), bout.fencer_a)
        ratings[key_a] = _finite_rating(rating_a + change, bout.fencer_a)
        ratings[key_b] = _finite_rating(rating_b - change, bout.fencer_b)
        past_actual_total += actual

    scored = [prediction for prediction in predictions if prediction.scored]
    elo_pairs = [(p.predicted, p.actual) for p in scored]
    return BacktestResult(
        bout_count=len(bouts),
        scored_count=len(scored),
        warmup=warmup,
        draw_count=sum(1 for p in scored if p.actual == 0.5),
        no_favorite_count=sum(1 for p in scored if p.predicted == 0.5),
        initial_rating=initial,
        k_factor=k_factor,
        elo=score_predictions(elo_pairs),
        coin_flip=score_predictions((0.5, p.actual) for p in scored),
        base_rate=score_predictions((p.base_rate_predicted, p.actual) for p in scored),
        calibration=calibration_buckets(elo_pairs),
        predictions=predictions,
    )


def _metrics_dict(metrics: Metrics) -> dict[str, Any]:
    return {
        "count": metrics.count,
        "brier_score": metrics.brier_score,
        "log_loss": metrics.log_loss,
        "accuracy": metrics.accuracy,
    }


def backtest_to_dict(
    result: BacktestResult, warnings: list[str] | None = None
) -> dict[str, Any]:
    """JSON-ready dict for a backtest result, predictions included.

    Numbers are unrounded, so the file can be re-scored independently.
    ``warnings`` carries the data-quality warnings from the report
    builder when the CLI supplies them.
    """
    return {
        "mode": "backtest",
        "bout_count": result.bout_count,
        "scored_count": result.scored_count,
        "warmup": result.warmup,
        "draw_count": result.draw_count,
        "no_favorite_count": result.no_favorite_count,
        "model": {
            "initial_rating": result.initial_rating,
            "k_factor": result.k_factor,
            "log_loss_epsilon": LOG_LOSS_EPSILON,
        },
        "metrics": {
            "elo": _metrics_dict(result.elo),
            "coin_flip": _metrics_dict(result.coin_flip),
            "expanding_base_rate": _metrics_dict(result.base_rate),
        },
        "calibration": [
            {
                "lower": bucket.lower,
                "upper": bucket.upper,
                "count": bucket.count,
                "mean_predicted": bucket.mean_predicted,
                "mean_actual": bucket.mean_actual,
            }
            for bucket in result.calibration
        ],
        "predictions": [
            {
                "date": p.date,
                "fencer_a": p.fencer_a,
                "fencer_b": p.fencer_b,
                "rating_a_before": p.rating_a_before,
                "rating_b_before": p.rating_b_before,
                "predicted": p.predicted,
                "base_rate_predicted": p.base_rate_predicted,
                "actual": p.actual,
                "scored": p.scored,
            }
            for p in result.predictions
        ],
        "warnings": list(warnings) if warnings else [],
    }


def _format_score(value: float | None) -> str:
    return "n/a" if value is None else f"{value:.4f}"


def backtest_to_markdown(
    result: BacktestResult, warnings: list[str] | None = None
) -> str:
    """Render a backtest result as Markdown (metrics and calibration).

    Per-bout predictions are in the JSON output, not here, so this
    stays readable on large files. Empty calibration buckets are
    omitted from the table.
    """
    lines = [
        "# Elo Backtest (walk-forward)",
        "",
        f"Bouts: {result.bout_count} total, {result.scored_count} scored, "
        f"{result.warmup} warmup (ratings updated, not scored). "
        f"Scored draws: {result.draw_count}. "
        f"Scored bouts with no favorite (prediction exactly 0.5): "
        f"{result.no_favorite_count}.",
        "",
        "Each bout is predicted from the ratings before it, scored, and "
        "only then used to update the ratings, so no result leaks into "
        "its own prediction. The prediction is fencer A's expected "
        "score (1 for a win, 0.5 for a draw, 0 for a loss). Brier score "
        "and log loss are lower-is-better; accuracy gives half credit "
        "for a draw or a bout with no favorite.",
        "",
        "| Model | Brier score | Log loss | Accuracy |",
        "|---|---:|---:|---:|",
    ]
    for label, metrics in (
        ("Elo (pre-bout)", result.elo),
        ("Coin flip (always 0.5)", result.coin_flip),
        ("Expanding base rate", result.base_rate),
    ):
        lines.append(
            f"| {label} | {_format_score(metrics.brier_score)} | "
            f"{_format_score(metrics.log_loss)} | "
            f"{_format_score(metrics.accuracy)} |"
        )
    lines += [
        "",
        "## Calibration (Elo predictions)",
        "",
        "Mean predicted vs mean actual outcome per prediction range. "
        "The last range includes 1.0. Empty ranges are omitted; small "
        "counts are noisy.",
        "",
        "| Predicted range | Bouts | Mean predicted | Mean actual |",
        "|---|---:|---:|---:|",
    ]
    for bucket in result.calibration:
        if bucket.count == 0:
            continue
        lines.append(
            f"| {bucket.lower:.1f} to {bucket.upper:.1f} | {bucket.count} | "
            f"{_format_score(bucket.mean_predicted)} | "
            f"{_format_score(bucket.mean_actual)} |"
        )
    if warnings:
        lines += ["", "## Warnings", ""]
        lines += [f"- {warning}" for warning in warnings]
    lines.append("")
    return "\n".join(lines)
