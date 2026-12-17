"""Command line interface.

Exit codes: 0 on success; 1 for file, data, or rating errors (reported
on stderr, never as a traceback); 2 for usage errors, including
out-of-range ``--initial-rating`` and ``--k-factor`` values (handled by
argparse). The report goes to stdout, or to ``--output``; warnings and
errors always go to stderr so piped JSON on stdout stays
machine-readable. With ``--backtest`` the output is the walk-forward
backtest (metrics, calibration, and in JSON every pre-bout prediction)
instead of the athlete report; see ``backtest.py`` for the method.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import sys
import tempfile
from pathlib import Path

from . import __version__
from .backtest import backtest_bouts, backtest_to_dict, backtest_to_markdown
from .models import BoutDataError
from .parsing import load_bouts, parse_bouts
from .ratings import (
    DEFAULT_INITIAL_RATING,
    DEFAULT_K_FACTOR,
    MAX_INITIAL_RATING,
    MAX_K_FACTOR,
)
from .report import build_report, report_to_markdown


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="fencing-analytics",
        description="Analyze fencing bout results from a CSV file: "
        "per-athlete statistics, Elo ratings, and head-to-head records.",
        epilog="examples:\n"
        "  fencing-analytics examples/sample_bouts.csv\n"
        "  fencing-analytics examples/sample_bouts.csv --format json --output report.json\n"
        "  fencing-analytics examples/sample_bouts.csv --backtest\n"
        "  cat bouts.csv | fencing-analytics - --format json\n",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("input", help="path to a bout results CSV file, or - for stdin")
    parser.add_argument(
        "--format",
        choices=["markdown", "json"],
        default="markdown",
        help="report format (default: markdown)",
    )
    parser.add_argument("--output", help="write the report to this file instead of stdout")
    parser.add_argument(
        "--initial-rating",
        type=float,
        default=DEFAULT_INITIAL_RATING,
        help=f"starting Elo rating, between {-MAX_INITIAL_RATING:,.0f} and "
        f"{MAX_INITIAL_RATING:,.0f} (default: {DEFAULT_INITIAL_RATING:g})",
    )
    parser.add_argument(
        "--k-factor",
        type=float,
        default=DEFAULT_K_FACTOR,
        help=f"Elo K factor, how fast ratings move, greater than 0 and at "
        f"most {MAX_K_FACTOR:,.0f} (default: {DEFAULT_K_FACTOR:g})",
    )
    parser.add_argument(
        "--backtest",
        action="store_true",
        help="walk-forward backtest instead of the athlete report: predict "
        "each bout from pre-bout Elo ratings, then score Brier, log loss, "
        "accuracy, and calibration against coin flip and base rate baselines",
    )
    parser.add_argument(
        "--backtest-warmup",
        type=int,
        default=0,
        metavar="N",
        help="with --backtest, update ratings on the first N chronological "
        "bouts without scoring them (default: 0)",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    return parser


def _write_output(path: Path, text: str) -> None:
    """Write atomically: a failure never leaves a half-written report."""
    handle, temp_name = tempfile.mkstemp(
        dir=path.parent, prefix=path.name + ".", suffix=".tmp"
    )
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as temp_file:
            temp_file.write(text)
        os.replace(temp_name, path)
    except BaseException:
        try:
            os.unlink(temp_name)
        except OSError:
            pass
        raise


def main(argv: list[str] | None = None) -> int:
    """Run the CLI and return an exit code (see module docstring)."""
    parser = _build_parser()
    args = parser.parse_args(argv)
    if not math.isfinite(args.initial_rating) or abs(args.initial_rating) > MAX_INITIAL_RATING:
        parser.error(
            f"--initial-rating must be a finite number between "
            f"{-MAX_INITIAL_RATING:,.0f} and {MAX_INITIAL_RATING:,.0f}"
        )
    if not math.isfinite(args.k_factor) or not 0 < args.k_factor <= MAX_K_FACTOR:
        parser.error(
            f"--k-factor must be a finite number greater than 0 and at "
            f"most {MAX_K_FACTOR:,.0f}"
        )
    if args.backtest_warmup < 0:
        parser.error("--backtest-warmup must be at least 0")
    if args.backtest_warmup and not args.backtest:
        parser.error("--backtest-warmup only applies with --backtest")

    if args.output and args.input != "-":
        # Refuse to destroy the source data with its own report.
        if Path(args.output).resolve() == Path(args.input).resolve():
            print("error: --output must not be the same file as the input", file=sys.stderr)
            return 1

    try:
        if args.input == "-":
            # newline="" so the csv module sees the original line
            # endings, matching load_bouts. Not every stdin object
            # supports reconfigure (StringIO in tests does not).
            reconfigure = getattr(sys.stdin, "reconfigure", None)
            if reconfigure is not None:
                try:
                    reconfigure(newline="")
                except (ValueError, OSError):
                    pass
            bouts = parse_bouts(sys.stdin.read())
        else:
            bouts = load_bouts(args.input)
    except FileNotFoundError:
        print(f"error: file not found: {args.input}", file=sys.stderr)
        return 1
    except IsADirectoryError:
        print(f"error: input is a directory, not a CSV file: {args.input}", file=sys.stderr)
        return 1
    except UnicodeDecodeError:
        print(f"error: input is not valid UTF-8 text: {args.input}", file=sys.stderr)
        return 1
    except BoutDataError as exc:
        for error in exc.errors:
            print(f"error: {error}", file=sys.stderr)
        return 1
    except OSError as exc:
        print(f"error: could not read {args.input}: {exc.strerror or exc}", file=sys.stderr)
        return 1

    try:
        # The report is built even in backtest mode, so both modes share
        # the same data-quality warnings and rating validation. The
        # backtest then runs its own walk-forward pass for predictions.
        report = build_report(bouts, initial=args.initial_rating, k_factor=args.k_factor)
        backtest = (
            backtest_bouts(
                bouts,
                initial=args.initial_rating,
                k_factor=args.k_factor,
                warmup=args.backtest_warmup,
            )
            if args.backtest
            else None
        )
    except ValueError as exc:
        # Rating parameter, warmup, or non-finite rating errors: a clean
        # one-line error and exit 1, like other data errors.
        print(f"error: {exc}", file=sys.stderr)
        return 1
    for warning in report["warnings"]:
        print(f"warning: {warning}", file=sys.stderr)

    if args.format == "json":
        payload = (
            backtest_to_dict(backtest, warnings=report["warnings"])
            if backtest is not None
            else report
        )
        try:
            # allow_nan=False: a non-finite number must fail here rather
            # than be written as Infinity or NaN, which are not valid JSON.
            text = json.dumps(payload, indent=2, ensure_ascii=False, allow_nan=False) + "\n"
        except ValueError as exc:
            print(f"error: report contains a non-finite number: {exc}", file=sys.stderr)
            return 1
    elif backtest is not None:
        text = backtest_to_markdown(backtest, warnings=report["warnings"])
    else:
        text = report_to_markdown(report)

    if args.output:
        try:
            _write_output(Path(args.output), text)
        except OSError as exc:
            print(
                f"error: could not write {args.output}: {exc.strerror or exc}",
                file=sys.stderr,
            )
            return 1
    else:
        try:
            sys.stdout.write(text)
        except BrokenPipeError:
            # Downstream closed the pipe (for example `| head`). That is
            # not a data error; exit quietly like other Unix tools.
            try:
                sys.stdout.close()
            except OSError:
                pass
            return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
