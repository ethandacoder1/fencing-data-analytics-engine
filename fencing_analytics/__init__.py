"""Fencing bout analytics: parsing, athlete statistics, and Elo ratings.

The public API is re-exported here from the focused submodules
(``models``, ``parsing``, ``ratings``, ``analytics``, ``report``,
``backtest``), which can also be imported directly.
"""
from .analytics import athlete_statistics, head_to_head, strength_of_schedule
from .backtest import (
    BacktestResult,
    backtest_bouts,
    backtest_to_dict,
    backtest_to_markdown,
    calibration_buckets,
    score_predictions,
)
from .models import Bout, BoutDataError, clean_name, name_key
from .parsing import load_bouts, parse_bouts
from .ratings import elo_history, elo_ratings, expected_score
from .report import build_report, report_to_markdown

__all__ = [
    "BacktestResult", "Bout", "BoutDataError", "athlete_statistics",
    "backtest_bouts", "backtest_to_dict", "backtest_to_markdown",
    "build_report", "calibration_buckets", "clean_name", "elo_history",
    "elo_ratings", "expected_score", "head_to_head", "load_bouts",
    "name_key", "parse_bouts", "report_to_markdown",
    "score_predictions", "strength_of_schedule",
]
__version__ = "0.3.0"
