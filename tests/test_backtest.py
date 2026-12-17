"""Backtest math, no-leakage ordering, baselines, and synthetic recovery."""
import importlib.util
import json
import math
import statistics
import unittest
from datetime import date
from pathlib import Path

from fencing_analytics import (
    Bout,
    backtest_bouts,
    backtest_to_dict,
    backtest_to_markdown,
    calibration_buckets,
    elo_ratings,
    expected_score,
    score_predictions,
)

ROOT = Path(__file__).resolve().parent.parent


def bout(a, b, score_a, score_b, day=1):
    return Bout(a, b, score_a, score_b, date=date(2026, 1, day))


class ScorePredictionsTests(unittest.TestCase):
    def test_coin_flip_known_values(self):
        metrics = score_predictions([(0.5, 1.0), (0.5, 0.0)])
        self.assertEqual(metrics.count, 2)
        self.assertAlmostEqual(metrics.brier_score, 0.25)
        self.assertAlmostEqual(metrics.log_loss, math.log(2))
        self.assertAlmostEqual(metrics.accuracy, 0.5)

    def test_known_values_for_confident_predictions(self):
        # Brier: ((0.8-1)^2 + (0.8-0)^2) / 2 = 0.34.
        # Log loss: -(ln 0.8 + ln 0.2) / 2. Favorite wins once, loses once.
        metrics = score_predictions([(0.8, 1.0), (0.8, 0.0)])
        self.assertAlmostEqual(metrics.brier_score, 0.34)
        self.assertAlmostEqual(metrics.log_loss, -(math.log(0.8) + math.log(0.2)) / 2)
        self.assertAlmostEqual(metrics.accuracy, 0.5)

    def test_perfect_predictions_score_near_zero(self):
        metrics = score_predictions([(1.0, 1.0), (0.0, 0.0)])
        self.assertEqual(metrics.brier_score, 0.0)
        # Clipping keeps log loss tiny but finite instead of log(1) games.
        self.assertLess(metrics.log_loss, 1e-12)
        self.assertEqual(metrics.accuracy, 1.0)

    def test_confident_wrong_prediction_log_loss_is_clipped_not_infinite(self):
        metrics = score_predictions([(1.0, 0.0)])
        self.assertEqual(metrics.brier_score, 1.0)
        self.assertTrue(math.isfinite(metrics.log_loss))
        # About -ln(1e-15), the clipping cap, instead of infinity.
        self.assertAlmostEqual(metrics.log_loss, 34.54, delta=0.01)
        self.assertEqual(metrics.accuracy, 0.0)

    def test_draw_gets_half_accuracy_credit(self):
        metrics = score_predictions([(0.8, 0.5)])
        self.assertAlmostEqual(metrics.brier_score, 0.09)
        self.assertAlmostEqual(
            metrics.log_loss, -(0.5 * math.log(0.8) + 0.5 * math.log(0.2))
        )
        self.assertEqual(metrics.accuracy, 0.5)

    def test_no_favorite_gets_half_accuracy_credit(self):
        self.assertEqual(score_predictions([(0.5, 1.0)]).accuracy, 0.5)
        self.assertEqual(score_predictions([(0.5, 0.0)]).accuracy, 0.5)

    def test_empty_input_has_no_scores(self):
        metrics = score_predictions([])
        self.assertEqual(metrics.count, 0)
        self.assertIsNone(metrics.brier_score)
        self.assertIsNone(metrics.log_loss)
        self.assertIsNone(metrics.accuracy)

    def test_invalid_pairs_are_rejected(self):
        for pairs in (
            [(1.1, 1.0)],
            [(-0.1, 0.0)],
            [(0.5, 2.0)],
            [(float("nan"), 1.0)],
            [(True, 1.0)],
            [("0.5", 1.0)],
        ):
            with self.subTest(pairs=pairs):
                with self.assertRaises(ValueError):
                    score_predictions(pairs)

    def test_swapping_perspective_leaves_metrics_unchanged(self):
        pairs = [(0.8, 1.0), (0.3, 0.0), (0.6, 0.5), (0.5, 1.0)]
        flipped = [(1.0 - p, 1.0 - y) for p, y in pairs]
        # Equal up to floating-point rounding in 1 - p.
        one, other = score_predictions(pairs), score_predictions(flipped)
        self.assertAlmostEqual(one.brier_score, other.brier_score)
        self.assertAlmostEqual(one.log_loss, other.log_loss)
        self.assertEqual(one.accuracy, other.accuracy)


class CalibrationTests(unittest.TestCase):
    def test_bucket_assignment_and_means(self):
        pairs = [(0.05, 0.0), (0.09, 1.0), (0.1, 1.0),
                 (0.5, 1.0), (0.99, 1.0), (1.0, 0.0)]
        buckets = calibration_buckets(pairs)
        self.assertEqual(len(buckets), 10)
        self.assertEqual([b.count for b in buckets],
                         [2, 1, 0, 0, 0, 1, 0, 0, 0, 2])
        # 0.1 starts the second bucket; 1.0 is included in the last.
        self.assertAlmostEqual(buckets[0].mean_predicted, 0.07)
        self.assertAlmostEqual(buckets[0].mean_actual, 0.5)
        self.assertAlmostEqual(buckets[9].mean_predicted, 0.995)
        self.assertAlmostEqual(buckets[9].mean_actual, 0.5)

    def test_empty_buckets_have_none_means(self):
        buckets = calibration_buckets([(0.5, 1.0)])
        empty = buckets[0]
        self.assertEqual(empty.count, 0)
        self.assertIsNone(empty.mean_predicted)
        self.assertIsNone(empty.mean_actual)
        self.assertEqual((empty.lower, empty.upper), (0.0, 0.1))

    def test_invalid_bucket_count_is_rejected(self):
        for count in (0, -1, 2.5, True):
            with self.subTest(count=count):
                with self.assertRaises(ValueError):
                    calibration_buckets([], bucket_count=count)


class BacktestBoutsTests(unittest.TestCase):
    def test_prediction_uses_ratings_before_the_bout(self):
        # No leakage: the first prediction is 0.5 even though A wins,
        # because nobody has a track record yet. Only the second bout
        # sees the updated 1516 vs 1484 ratings.
        result = backtest_bouts([bout("A", "B", 5, 3, day=1),
                                 bout("A", "B", 5, 3, day=2)])
        first, second = result.predictions
        self.assertEqual(first.predicted, 0.5)
        self.assertEqual((first.rating_a_before, first.rating_b_before),
                         (1500.0, 1500.0))
        self.assertEqual((second.rating_a_before, second.rating_b_before),
                         (1516.0, 1484.0))
        self.assertAlmostEqual(second.predicted, expected_score(1516.0, 1484.0))
        self.assertAlmostEqual(second.predicted, 0.5459, places=4)

    def test_bouts_are_sorted_chronologically(self):
        later = bout("A", "B", 5, 3, day=2)
        earlier = bout("C", "D", 5, 3, day=1)
        result = backtest_bouts([later, earlier])
        self.assertEqual([p.date for p in result.predictions],
                         ["2026-01-01", "2026-01-02"])
        self.assertEqual(result.predictions[0].fencer_a, "C")

    def test_changing_bout_order_changes_predictions(self):
        # Same three results, different chronology: walk-forward
        # predictions must differ, because ratings carry history.
        original = [bout("A", "B", 5, 3, day=1),
                    bout("C", "B", 5, 3, day=2),
                    bout("A", "C", 5, 3, day=3)]
        reordered = [bout("A", "C", 5, 3, day=1),
                     bout("C", "B", 5, 3, day=2),
                     bout("A", "B", 5, 3, day=3)]
        first = [p.predicted for p in backtest_bouts(original).predictions]
        second = [p.predicted for p in backtest_bouts(reordered).predictions]
        self.assertNotEqual(first, second)

    def test_draws_are_scored_as_half(self):
        result = backtest_bouts([bout("A", "B", 5, 3, day=1),
                                 bout("A", "B", 4, 4, day=2)])
        self.assertEqual(result.predictions[1].actual, 0.5)
        self.assertEqual(result.draw_count, 1)
        # Half credit for the no-favorite first bout and the draw.
        self.assertEqual(result.elo.accuracy, 0.5)
        # Coin flip Brier: (0.25 + 0) / 2, because it nails the draw.
        self.assertAlmostEqual(result.coin_flip.brier_score, 0.125)
        self.assertAlmostEqual(result.coin_flip.log_loss, math.log(2))

    def test_warmup_updates_ratings_without_scoring(self):
        bouts = [bout("A", "B", 5, 3, day=day) for day in (1, 2, 3)]
        result = backtest_bouts(bouts, warmup=2)
        self.assertEqual([p.scored for p in result.predictions],
                         [False, False, True])
        self.assertEqual(result.scored_count, 1)
        self.assertEqual(result.elo.count, 1)
        # The scored prediction still uses ratings earned in warmup.
        self.assertGreater(result.predictions[2].rating_a_before, 1516.0)
        # Base rate for bout 3 uses both warmup outcomes: (2+1)/(2+2).
        self.assertAlmostEqual(result.predictions[2].base_rate_predicted, 0.75)

    def test_warmup_and_empty_input_validation(self):
        bouts = [bout("A", "B", 5, 3)]
        for kwargs in ({"warmup": -1}, {"warmup": 1}, {"warmup": 1.5},
                       {"warmup": True}):
            with self.subTest(kwargs=kwargs):
                with self.assertRaises(ValueError):
                    backtest_bouts(bouts, **kwargs)
        with self.assertRaises(ValueError):
            backtest_bouts([])

    def test_expanding_base_rate_uses_only_past_bouts(self):
        # A wins, then A loses, then a third bout. The base rate starts
        # at 0.5, moves to (1+1)/(1+2) after the win, and returns to
        # (1+1)/(2+2) after the loss. It never sees the current bout.
        bouts = [bout("A", "B", 5, 3, day=1),
                 bout("A", "B", 3, 5, day=2),
                 bout("A", "B", 5, 3, day=3)]
        result = backtest_bouts(bouts)
        base = [p.base_rate_predicted for p in result.predictions]
        self.assertAlmostEqual(base[0], 0.5)
        self.assertAlmostEqual(base[1], 2 / 3)
        self.assertAlmostEqual(base[2], 0.5)

    def test_swapping_columns_leaves_elo_metrics_unchanged(self):
        bouts = [bout("A", "B", 5, 3, day=1),
                 bout("C", "A", 5, 4, day=2),
                 bout("B", "C", 4, 4, day=3)]
        swapped = [Bout(b.fencer_b, b.fencer_a, b.score_b, b.score_a,
                        date=b.date) for b in bouts]
        original = backtest_bouts(bouts)
        flipped = backtest_bouts(swapped)
        # Equal up to floating-point rounding in 1 - p.
        self.assertAlmostEqual(original.elo.brier_score, flipped.elo.brier_score)
        self.assertAlmostEqual(original.elo.log_loss, flipped.elo.log_loss)
        self.assertEqual(original.elo.accuracy, flipped.elo.accuracy)
        self.assertEqual(original.coin_flip, flipped.coin_flip)
        for one, other in zip(original.predictions, flipped.predictions):
            self.assertAlmostEqual(one.predicted, 1.0 - other.predicted)
            self.assertAlmostEqual(one.actual, 1.0 - other.actual)

    def test_name_variants_share_one_rating(self):
        result = backtest_bouts([bout("ALEX RIVERS", "B", 5, 3, day=1),
                                 bout("alex rivers", "B", 5, 3, day=2)])
        self.assertEqual(result.predictions[1].rating_a_before, 1516.0)

    def test_rating_parameter_validation_matches_ratings_module(self):
        bouts = [bout("A", "B", 5, 3)]
        for kwargs in ({"k_factor": 0}, {"k_factor": float("inf")},
                       {"initial": float("nan")}, {"initial": 2_000_000}):
            with self.subTest(kwargs=kwargs):
                with self.assertRaises(ValueError):
                    backtest_bouts(bouts, **kwargs)

    def test_dict_and_markdown_rendering(self):
        result = backtest_bouts([bout("A", "B", 5, 3, day=1),
                                 bout("A", "B", 3, 5, day=2)])
        payload = backtest_to_dict(result, warnings=["example warning"])
        json.dumps(payload)  # Must be JSON-serializable as returned.
        self.assertEqual(payload["mode"], "backtest")
        self.assertEqual(payload["scored_count"], 2)
        self.assertEqual(len(payload["predictions"]), 2)
        self.assertEqual(payload["metrics"]["elo"]["count"], 2)
        self.assertEqual(len(payload["calibration"]), 10)
        self.assertEqual(payload["warnings"], ["example warning"])

        markdown = backtest_to_markdown(result, warnings=["example warning"])
        self.assertIn("| Elo (pre-bout) |", markdown)
        self.assertIn("| Coin flip (always 0.5) |", markdown)
        self.assertIn("## Calibration (Elo predictions)", markdown)
        self.assertIn("- example warning", markdown)
        self.assertNotIn("\u2014", markdown)


class SyntheticExperimentTests(unittest.TestCase):
    """The simulation recovers a known signal. It is not real fencing."""

    @classmethod
    def setUpClass(cls):
        path = ROOT / "experiments" / "synthetic_backtest.py"
        spec = importlib.util.spec_from_file_location("synthetic_backtest", path)
        cls.module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.module)
        cls.bouts, cls.latent = cls.module.generate_synthetic_bouts()

    def test_generation_is_deterministic_and_labeled_synthetic(self):
        again_bouts, again_latent = self.module.generate_synthetic_bouts()
        self.assertEqual(self.bouts[:10], again_bouts[:10])
        self.assertEqual(self.latent, again_latent)
        self.assertTrue(all("Synthetic" in name for name in self.latent))
        self.assertTrue(
            all("not real fencing" in b.event for b in self.bouts)
        )
        self.assertIn("Not real fencing", self.module.__doc__)

    def test_backtest_recovers_signal_better_than_baselines(self):
        result = backtest_bouts(self.bouts, warmup=self.module.WARMUP)
        self.assertEqual(result.scored_count, 1600)
        self.assertLess(result.elo.brier_score,
                        result.coin_flip.brier_score - 0.04)
        self.assertLess(result.elo.log_loss, result.coin_flip.log_loss - 0.1)
        self.assertGreater(result.elo.accuracy, 0.68)
        # Random A/B assignment means the base rate has nothing to learn.
        self.assertGreater(result.base_rate.brier_score, 0.24)
        self.assertLess(result.elo.brier_score, result.base_rate.brier_score)

    def test_final_ratings_correlate_with_latent_strength(self):
        final = elo_ratings(self.bouts)
        correlation = statistics.correlation(
            [self.latent[name] for name in self.latent],
            [final[name] for name in self.latent],
        )
        self.assertGreater(correlation, 0.9)


if __name__ == "__main__":
    unittest.main()
