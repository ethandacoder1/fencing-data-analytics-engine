"""Synthetic validation of the walk-forward backtest. Not real fencing.

This script invents a league where the truth is known, then checks
whether the backtest can recover that truth better than guessing.

How the invented league works:

- 40 fictional athletes each get a hidden "latent strength" drawn from
  a normal distribution centered at 1500 with standard deviation 200.
- 2000 bouts are generated with a fixed random seed, so every run
  produces exactly the same data. In each bout two athletes are picked
  at random (so the fencer_a column carries no information), and the
  winner is drawn with probability given by the Elo expected score
  formula applied to the hidden strengths. The recorded score is 5 for
  the winner and a random 0 to 4 for the loser. There are no draws.
- The backtest then runs on the recorded bouts only. It never sees the
  hidden strengths. The first 400 bouts are warmup (ratings update, not
  scored) and the remaining 1600 are scored.

What this proves and what it does not:

- It proves the implementation works: when a real signal of this shape
  exists, pre-bout Elo predictions beat a coin flip on Brier score,
  log loss, and accuracy, and the final ratings correlate strongly
  with the hidden strengths.
- It does not prove Elo predicts real fencing. The data was generated
  with the same expected-score curve the model assumes, so recovering
  the signal is partly built in. Real fencers may not follow that
  curve, strengths change over time, and pool and tableau bouts may
  behave differently. Only a backtest on real, held-out historical
  bouts could test that, and this repository contains no such data.
  No College Fencing Central code or data is used here.

Run from the repository root:

    python experiments/synthetic_backtest.py
    python experiments/synthetic_backtest.py --output-csv /tmp/synthetic.csv
    python -m fencing_analytics /tmp/synthetic.csv --backtest --backtest-warmup 400
"""
from __future__ import annotations

import argparse
import csv
import random
import statistics
import sys
from datetime import date, timedelta
from pathlib import Path

# Allow running as a plain script from the repository root without
# installing the package: Python puts this file's folder on sys.path,
# not the repository root, so add the root explicitly.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fencing_analytics import Bout, backtest_bouts, elo_ratings, expected_score

SEED = 42
ATHLETE_COUNT = 40
BOUT_COUNT = 2000
LATENT_MEAN = 1500.0
LATENT_SD = 200.0
WARMUP = 400
EVENT_NAME = "Synthetic simulation (not real fencing)"


def generate_synthetic_bouts(
    seed: int = SEED,
    athlete_count: int = ATHLETE_COUNT,
    bout_count: int = BOUT_COUNT,
    latent_sd: float = LATENT_SD,
) -> tuple[list[Bout], dict[str, float]]:
    """Generate fictional bouts and return them with the hidden strengths.

    The strengths are returned only so the caller can check how well
    the ratings recover them. They are not part of the bout data.
    """
    rng = random.Random(seed)
    names = [f"Synthetic Fencer {number:02d}" for number in range(1, athlete_count + 1)]
    latent = {name: rng.gauss(LATENT_MEAN, latent_sd) for name in names}
    bouts = []
    for index in range(bout_count):
        fencer_a, fencer_b = rng.sample(names, 2)
        win_probability_a = expected_score(latent[fencer_a], latent[fencer_b])
        a_wins = rng.random() < win_probability_a
        loser_score = rng.randrange(0, 5)
        bouts.append(
            Bout(
                fencer_a=fencer_a,
                fencer_b=fencer_b,
                score_a=5 if a_wins else loser_score,
                score_b=loser_score if a_wins else 5,
                # 20 bouts per day; order within a day is generation order.
                date=date(2026, 1, 1) + timedelta(days=index // 20),
                weapon="epee",
                event=EVENT_NAME,
                stage="pool",
            )
        )
    return bouts, latent


def write_csv(bouts: list[Bout], path: Path) -> None:
    """Write generated bouts as a CSV the CLI can read back."""
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(
            ["date", "fencer_a", "fencer_b", "score_a", "score_b",
             "weapon", "event", "stage"]
        )
        for bout in bouts:
            writer.writerow(
                [bout.date.isoformat(), bout.fencer_a, bout.fencer_b,
                 bout.score_a, bout.score_b, bout.weapon, bout.event, bout.stage]
            )


def _print_metrics(label: str, result) -> None:
    print(f"{label}: {result.scored_count} scored bouts, {result.warmup} warmup")
    for name, metrics in (
        ("Elo (pre-bout)", result.elo),
        ("Coin flip", result.coin_flip),
        ("Expanding base rate", result.base_rate),
    ):
        print(
            f"  {name:22s} Brier {metrics.brier_score:.4f}  "
            f"log loss {metrics.log_loss:.4f}  accuracy {metrics.accuracy:.4f}"
        )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Synthetic walk-forward backtest validation (not real fencing)."
    )
    parser.add_argument(
        "--output-csv",
        help="also write the generated bouts to this CSV path, "
        "for example to run the CLI --backtest on them",
    )
    args = parser.parse_args(argv)

    bouts, latent = generate_synthetic_bouts()
    print(
        f"Synthetic league: {ATHLETE_COUNT} fictional athletes, {BOUT_COUNT} "
        f"generated bouts, seed {SEED}, latent strength SD {LATENT_SD:g}. "
        "Not real fencing data."
    )
    _print_metrics("All bouts scored", backtest_bouts(bouts))
    _print_metrics(
        "After warmup", backtest_bouts(bouts, warmup=WARMUP)
    )
    final_ratings = elo_ratings(bouts)
    correlation = statistics.correlation(
        [latent[name] for name in latent],
        [final_ratings[name] for name in latent],
    )
    print(f"Correlation of final Elo with hidden latent strength: {correlation:.4f}")
    if args.output_csv:
        write_csv(bouts, Path(args.output_csv))
        print(f"Wrote generated bouts to {args.output_csv}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
