"""Assemble the full report dict and render it as Markdown.

The report is a plain JSON-serializable dict with a versioned shape
(``schema_version``), documented in ``examples/report.schema.json``.
It contains no timestamps, so the same input always produces byte-for-byte
the same output, which makes reports easy to diff and test.
"""
from __future__ import annotations

from collections import Counter
from typing import Any

from .analytics import athlete_statistics, head_to_head
from .models import POOL_TARGET, TABLEAU_TARGET, Bout, name_key
from .ratings import DEFAULT_INITIAL_RATING, DEFAULT_K_FACTOR, run_elo

SCHEMA_VERSION = 1


def _score_warnings(bouts: list[Bout]) -> list[str]:
    """Flag scores that do not fit the usual format for their stage.

    Pool bouts are normally fenced to 5 touches and tableau bouts to 15.
    A higher score is kept, not rejected, because variants exist
    (10-touch elimination, youth and veteran targets) and a hard limit
    would throw away real results. It is flagged because the more common
    explanations are a cumulative team relay total entered as one bout,
    a score typed into the wrong column, or a stage recorded wrong.
    Scores below the target are not flagged: time expiry and injury
    stoppages end bouts early all the time.
    """
    # category -> [count, first example]
    found: dict[str, list] = {}

    def flag(category: str, bout: Bout) -> None:
        entry = found.setdefault(category, [0, bout])
        entry[0] += 1

    for bout in bouts:
        high = max(bout.score_a, bout.score_b)
        tied = bout.score_a == bout.score_b
        if high == 0:
            flag("zero_zero", bout)
        elif bout.stage == "pool" and high > POOL_TARGET:
            flag("pool_over", bout)
        elif bout.stage == "tableau" and high > TABLEAU_TARGET:
            flag("tableau_over", bout)
        elif not bout.stage and high > TABLEAU_TARGET:
            flag("unstaged_over", bout)
        elif tied and (
            (bout.stage == "pool" and high >= POOL_TARGET)
            or (bout.stage == "tableau" and high >= TABLEAU_TARGET)
            or (not bout.stage and high >= TABLEAU_TARGET)
        ):
            # A tie at the winning target cannot happen under priority
            # rules as normally recorded, so the outcome may be wrong.
            flag("tied_at_target", bout)

    messages = {
        "pool_over": (
            "pool bout(s) with a score above {target}, which pool bouts "
            "are not normally fenced to; check for a team total, a wrong "
            "stage, or a data entry error"
        ),
        "tableau_over": (
            "tableau bout(s) with a score above {target}, which tableau "
            "bouts are not normally fenced to; check for a team total or "
            "a data entry error"
        ),
        "unstaged_over": (
            "bout(s) with no stage recorded and a score above {target}; "
            "check for a cumulative team relay total entered as one bout"
        ),
        "tied_at_target": (
            "bout(s) tied at or above the usual winning target; under "
            "priority rules the recorded outcome may be missing the "
            "priority winner"
        ),
        "zero_zero": (
            "bout(s) recorded 0-0, which no completed bout produces; "
            "check for a forfeit or a missing score"
        ),
    }
    targets = {
        "pool_over": POOL_TARGET,
        "tableau_over": TABLEAU_TARGET,
        "unstaged_over": TABLEAU_TARGET,
    }
    warnings = []
    for category in ("pool_over", "tableau_over", "unstaged_over",
                     "tied_at_target", "zero_zero"):
        if category not in found:
            continue
        count, example = found[category]
        message = messages[category].format(target=targets.get(category, ""))
        warnings.append(
            f"{count} {message} (for example {example.fencer_a} "
            f"{example.score_a}-{example.score_b} {example.fencer_b}); "
            "scores were kept as recorded"
        )
    return warnings


def _warnings(bouts: list[Bout]) -> list[str]:
    """Data-quality warnings that do not make the file unusable.

    Exact duplicate rows are kept, because a genuine rematch can produce
    the same score on the same day, but they are flagged because a
    duplicated export row is the more common explanation.
    """
    warnings: list[str] = []
    fingerprints = Counter(
        (
            bout.date,
            frozenset(
                {(name_key(bout.fencer_a), bout.score_a), (name_key(bout.fencer_b), bout.score_b)}
            ),
            bout.weapon,
            bout.event,
            bout.stage,
        )
        for bout in bouts
    )
    duplicate_rows = sum(count - 1 for count in fingerprints.values() if count > 1)
    if duplicate_rows:
        warnings.append(
            f"{duplicate_rows} exact duplicate bout row(s) detected and kept; "
            "check for a duplicated export if a rematch is unlikely"
        )
    warnings.extend(_score_warnings(bouts))
    dated = sum(1 for bout in bouts if bout.date is not None)
    if 0 < dated < len(bouts):
        warnings.append(
            "some bouts have no date; undated bouts are rated before dated "
            "ones, in input order"
        )
    weapons = sorted({bout.weapon for bout in bouts if bout.weapon})
    if len(weapons) > 1:
        warnings.append(
            f"multiple weapons in one file ({', '.join(weapons)}); "
            "ratings pool them together, so split the file per weapon "
            "for weapon-specific ratings"
        )
    return warnings


def build_report(
    bouts: list[Bout],
    initial: float = DEFAULT_INITIAL_RATING,
    k_factor: float = DEFAULT_K_FACTOR,
) -> dict[str, Any]:
    """Build the complete report for a non-empty list of bouts.

    Athletes are ranked by unrounded Elo, then indicator, then wins,
    then name, so display rounding never reorders athletes and ranking
    ties still render in a deterministic order. The reported ``elo``
    values are rounded to one decimal.
    """
    if not bouts:
        raise ValueError("at least one bout is required to build a report")
    statistics = athlete_statistics(bouts)
    run = run_elo(bouts, initial=initial, k_factor=k_factor)

    athletes = []
    for name, stats in statistics.items():
        athletes.append(
            {
                "name": name,
                "elo": round(run.final_ratings[name], 1) + 0.0,
                "bouts": stats["bouts"],
                "wins": stats["wins"],
                "losses": stats["losses"],
                "ties": stats["ties"],
                "win_rate": stats["win_rate"],
                "touches_scored": stats["touches_scored"],
                "touches_received": stats["touches_received"],
                "indicator": stats["indicator"],
                "average_margin": stats["average_margin"],
                "strength_of_schedule": run.strength_of_schedule[name],
                "form": stats["form"],
                "stage_records": stats["stage_records"],
                "rating_history": run.history[name],
            }
        )
    athletes.sort(
        key=lambda a: (
            -run.final_ratings[a["name"]],
            -a["indicator"],
            -a["wins"],
            a["name"],
        )
    )

    dates = sorted(bout.date for bout in bouts if bout.date is not None)
    return {
        "schema_version": SCHEMA_VERSION,
        "bout_count": len(bouts),
        "athlete_count": len(athletes),
        "date_range": (
            {"first": dates[0].isoformat(), "last": dates[-1].isoformat()}
            if dates
            else None
        ),
        "weapons": sorted({bout.weapon for bout in bouts if bout.weapon}),
        "events": sorted({bout.event for bout in bouts if bout.event}),
        "model": {
            "type": "elo",
            "initial_rating": float(initial),
            "k_factor": float(k_factor),
        },
        "warnings": _warnings(bouts),
        "athletes": athletes,
        "head_to_head": head_to_head(bouts),
    }


def _escape_cell(text: str) -> str:
    """Escape text for a Markdown table cell (pipes would split columns)."""
    return text.replace("\\", "\\\\").replace("|", "\\|").replace("\n", " ")


def _record(wins: int, losses: int, ties: int) -> str:
    return f"{wins}-{losses}-{ties}"


def report_to_markdown(report: dict[str, Any]) -> str:
    """Render a report from :func:`build_report` as Markdown tables."""
    model = report["model"]
    lines = [
        "# Fencing Analytics Report",
        "",
        f"Bouts analyzed: {report['bout_count']}  ",
        f"Athletes: {report['athlete_count']}  ",
    ]
    if report["date_range"]:
        lines.append(
            f"Dates: {report['date_range']['first']} to {report['date_range']['last']}  "
        )
    if report["events"]:
        lines.append(f"Events: {', '.join(_escape_cell(e) for e in report['events'])}  ")
    lines += [
        f"Model: Elo, initial rating {model['initial_rating']:g}, "
        f"K factor {model['k_factor']:g}",
        "",
    ]
    if report["warnings"]:
        lines.append("## Warnings")
        lines.append("")
        lines += [f"- {warning}" for warning in report["warnings"]]
        lines.append("")

    lines += [
        "## Athlete rankings",
        "",
        "| Athlete | Elo | W-L-T | Win rate | Touches | Indicator | Avg margin | Strength of schedule | Form |",
        "|---|---:|---|---:|---|---:|---:|---:|---|",
    ]
    for athlete in report["athletes"]:
        lines.append(
            f"| {_escape_cell(athlete['name'])} | {athlete['elo']:.1f} "
            f"| {_record(athlete['wins'], athlete['losses'], athlete['ties'])} "
            f"| {athlete['win_rate']:.0%} "
            f"| {athlete['touches_scored']}-{athlete['touches_received']} "
            f"| {athlete['indicator']:+d} | {athlete['average_margin']:+.2f} "
            f"| {athlete['strength_of_schedule']:.1f} | {athlete['form']} |"
        )

    if any(athlete["stage_records"] for athlete in report["athletes"]):
        lines += [
            "",
            "## Pool and tableau split",
            "",
            "| Athlete | Pool W-L-T | Tableau W-L-T |",
            "|---|---|---|",
        ]
        for athlete in report["athletes"]:
            cells = []
            for stage in ("pool", "tableau"):
                record = athlete["stage_records"].get(stage)
                cells.append(
                    _record(record["wins"], record["losses"], record["ties"])
                    if record
                    else "-"
                )
            lines.append(f"| {_escape_cell(athlete['name'])} | {cells[0]} | {cells[1]} |")

    if report["head_to_head"]:
        lines += [
            "",
            "## Head-to-head",
            "",
            "| Matchup | Bouts | Record (first-second-ties) | Touches |",
            "|---|---:|---|---|",
        ]
        for matchup in report["head_to_head"]:
            lines.append(
                f"| {_escape_cell(matchup['athlete_a'])} vs {_escape_cell(matchup['athlete_b'])} "
                f"| {matchup['bouts']} "
                f"| {_record(matchup['wins_a'], matchup['wins_b'], matchup['ties'])} "
                f"| {matchup['touches_a']}-{matchup['touches_b']} |"
            )
    return "\n".join(lines) + "\n"
