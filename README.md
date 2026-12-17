# Fencing Data Analytics Engine

[![Tests](https://github.com/ethandacoder1/fencing-data-analytics-engine/actions/workflows/tests.yml/badge.svg)](https://github.com/ethandacoder1/fencing-data-analytics-engine/actions/workflows/tests.yml)

Parse fencing bout results from CSV, validate and clean them, then compute
per-athlete statistics, Elo ratings, rating history, strength of schedule,
recent form, pool/tableau splits, and head-to-head records. Python 3.11+,
standard library only, no runtime dependencies.

Built by Ethan Zaydman, a Stevens Institute of Technology Artificial
Intelligence student and NCAA Division III epee fencer.

## What it does

- **CSV validation with line numbers.** Bad scores, impossible dates,
  unknown weapons or stages, self-bouts, and rows with extra fields are
  collected across the whole file and reported with physical line
  numbers, so one bad export can be fixed in a single pass. Malformed
  quoting, oversized fields, and empty or duplicate headers abort
  parsing instead, because row boundaries after them cannot be trusted.
- **Name normalization.** Casing, spacing, and Unicode spelling variants
  (`ALEX  RIVERS`, `alex rivers`, the two ways to type an accented name)
  merge into one athlete. Deliberate mixed case (`McDonald`,
  `van der Berg`) is preserved, and accents are never stripped, so
  `Jose` and `José` stay different athletes.
- **Fencing statistics.** Bouts, wins/losses/ties, win rate, touches
  scored and received, indicator (touches scored minus touches
  received), average margin, last-five form, pool vs tableau record
  split, and strength of schedule.
- **Sequential Elo ratings** in chronological order, with a rating
  history after every bout. The same file always produces the same
  report, byte for byte.
- **Warnings instead of silent acceptance.** Exact duplicate rows,
  scores above the usual target for their stage (for example a pool
  score above 5), mixed dated and undated bouts, and multiple weapons
  pooled into one rating list are kept as recorded and flagged.
- **Markdown or JSON output** from a CLI with documented exit codes,
  stdin support, and a versioned JSON schema
  (`examples/report.schema.json`).

## Installation

```bash
git clone https://github.com/ethandacoder1/fencing-data-analytics-engine.git
cd fencing-data-analytics-engine
pip install .
```

Or run it without installing, from the repository root:
`python -m fencing_analytics examples/sample_bouts.csv`

## Usage

```bash
fencing-analytics examples/sample_bouts.csv
fencing-analytics examples/sample_bouts.csv --format json --output report.json
cat bouts.csv | fencing-analytics - --format json
fencing-analytics bouts.csv --k-factor 16 --initial-rating 1200
fencing-analytics --help
```

Exit codes: `0` success; `1` file, data, or rating error (one line per
problem on stderr, never a traceback); `2` usage error, including
out-of-range rating parameters. `--initial-rating` must be between
-1000000 and 1000000 and `--k-factor` greater than 0 and at most
1000000; real Elo systems use far smaller values, and the limits exist
so an absurd parameter fails cleanly instead of producing infinite
ratings. Warnings always go to stderr, so JSON on stdout stays
machine-readable.

### Input format

One completed individual bout per row, with its final score. A team
match is not a bout: expand it into its individual bouts first, and do
not enter a cumulative team relay total (which runs to 45) as one row.
The winner is whoever has the higher score. There is no separate
outcome field, so a bout stopped early by injury or withdrawal counts
by its score at the stoppage, and a tie decided by priority but
recorded with equal scores counts as a draw.

Required columns:

| Column | Meaning |
|---|---|
| `fencer_a`, `fencer_b` | Athlete names. Casing, spacing, and Unicode variants merge. |
| `score_a`, `score_b` | Whole numbers from 0 to 99, ASCII digits, no sign or decimal point. Leading zeros are accepted (`05` is 5). |

Optional columns:

| Column | Meaning |
|---|---|
| `date` | Strict `YYYY-MM-DD`. Ratings run in date order. |
| `weapon` | `epee`, `foil`, or `sabre` (`saber` and `épée` also accepted). |
| `event` | Free text, for example `Autumn Open`. |
| `stage` | `pool` or `tableau` (`DE`, `knockout`, etc. map to tableau). |

The header must be the first row. Header names are case-insensitive and
a UTF-8 byte-order mark is tolerated. Every column needs a non-empty,
unique header name, including extra columns that are otherwise ignored;
a trailing comma in the header is an error. Blank lines after the
header are skipped, but a row with more fields than the header is an
error even if every field is blank, because the extra field usually
means the export shifted.

Pool bouts are normally fenced to 5 touches and tableau bouts to 15.
Scores above the usual target for the recorded stage are kept and
flagged with a warning, not rejected, because format variants exist
(10-touch elimination, youth and veteran targets). A score above 99 is
rejected. Scores below the target are not flagged: time expiry and
injury stoppages end bouts early. Ties are accepted and treated as
draws; a tie at or above the winning target is flagged, since it may
be missing the priority winner.

Two kinds of parse failure, handled differently:

- **Recoverable row errors** (bad score, impossible date, unknown
  weapon, extra fields) are collected across the file and reported
  together.
- **Structural errors** (unterminated quote, junk after a closing
  quote, a field larger than the CSV field limit, an empty or
  duplicate header, a missing required column) abort parsing at that
  record. Row errors collected before the structural error are still
  reported.

### Sample output

Generated from `examples/sample_bouts.csv`: 25 bouts, 6 fictional
athletes, a pool round robin plus tableau at two fictional events.

| Athlete | Elo | W-L-T | Win rate | Touches | Indicator | Avg margin | Strength of schedule | Form |
|---|---:|---|---:|---|---:|---:|---:|---|
| Maya Patel | 1555.9 | 8-3-0 | 73% | 82-61 | +21 | +1.91 | 1494.7 | WLWWL |
| Riley Chen | 1554.1 | 5-1-1 | 71% | 51-42 | +9 | +1.29 | 1505.3 | TWWWL |
| Alex Rivers | 1530.1 | 6-4-0 | 60% | 64-57 | +7 | +0.70 | 1508.8 | LWWLW |
| Sam Carter | 1474.2 | 2-4-0 | 33% | 28-36 | -8 | -1.33 | 1510.1 | WLLWL |
| Noah Brooks | 1453.5 | 2-6-0 | 25% | 19-38 | -19 | -2.38 | 1505.6 | LLWLW |
| Jordan Lee | 1432.3 | 1-6-1 | 12% | 27-37 | -10 | -1.25 | 1504.7 | LWLLL |

| Athlete | Pool W-L-T | Tableau W-L-T |
|---|---|---|
| Maya Patel | 6-2-0 | 2-1-0 |
| Riley Chen | 4-0-1 | 1-1-0 |
| Alex Rivers | 5-3-0 | 1-1-0 |
| Sam Carter | 2-3-0 | 0-1-0 |
| Noah Brooks | 2-6-0 | - |
| Jordan Lee | 1-6-1 | - |

The full Markdown report also includes a head-to-head table. The JSON
report (`examples/sample_report.json`, schema in
`examples/report.schema.json`) adds each athlete's rating history after
every bout. Reading the sample: Maya Patel tops the ratings despite
losing the Winter Classic final to Alex Rivers, because Elo counts
every bout, not just the last one. Sam Carter faced the strongest
schedule by pre-bout opponent rating (1510.1) and Maya Patel the
weakest (1494.7), which their win rates alone do not show.

### As a library

```python
from fencing_analytics import build_report, elo_ratings, load_bouts

bouts = load_bouts("examples/sample_bouts.csv")
report = build_report(bouts)
print(report["athletes"][0]["name"], report["athletes"][0]["elo"])
print(elo_ratings(bouts, k_factor=16))
```

`parse_bouts(csv_text)` parses a string and raises `BoutDataError` with
an `.errors` list. Hand-built `Bout` objects validate themselves with
the same rules as parsed rows: names must be strings, scores must be
integers, and the optional `weapon`, `event`, and `stage` fields accept
`None` for "not recorded" and reject other non-string types instead of
stringifying them.

## How it works

```mermaid
flowchart LR
    CSV[CSV file or stdin] --> P[parsing.py<br/>clean + validate]
    P --> B[list of Bout<br/>models.py invariants]
    B --> A[analytics.py<br/>records, form, head-to-head]
    B --> R[ratings.py<br/>sequential Elo + history]
    A --> REP[report.py<br/>build_report]
    R --> REP
    REP --> MD[Markdown]
    REP --> JSON[JSON + schema]
    CLI[cli.py] --> P
    CLI --> REP
```

Each module has one job: `models.py` owns the `Bout` invariants,
`parsing.py` turns CSV text into bouts, `ratings.py` is the Elo model,
`analytics.py` is descriptive statistics, `report.py` assembles and
renders, and `cli.py` is a thin argparse wrapper. The public API is
re-exported from `fencing_analytics/__init__.py`.

### The Elo model

Every athlete starts at 1500 (configurable). Before a bout, athlete A's
expected score is `1 / (1 + 10 ** ((Rb - Ra) / 400))`: equal ratings mean
0.5, and a 400-point advantage means about 0.91. After the bout, A moves
by `K * (actual - expected)` with K = 32 by default, where actual is 1
for a win, 0.5 for a tie, and 0 for a loss. B moves by the exact
opposite, so ratings are zero-sum: points transfer, never appear from
nowhere. Worked example: two 1500 athletes fence, the winner gains
`32 * (1 - 0.5) = 16` points and goes to 1516, the loser drops to 1484.
Bouts are processed in date order, with input order kept within a date.
Athletes are ranked by unrounded Elo, then indicator, then wins, then
name; the Elo values shown are rounded to one decimal, so two athletes
can display the same rating and still be ordered by the unrounded
values.

Definitions: win rate is wins divided by bouts (a tie is not a win, and
the W-L-T record is always shown beside it), indicator is touches
scored minus touches received, and form is the last five results,
oldest first. Strength of schedule is the mean Elo of the opponents
faced, measured immediately before each bout and counting repeat
opponents once per bout. An opponent's first bout counts at the initial
rating. Measuring before the bout means the result of that bout, and
everything after it, cannot inflate or deflate the schedule.

## Tests

The schema tests use `jsonschema` as a development-only dependency.

```bash
python -m pip install ".[dev]"
python -m unittest discover -s tests -v
```

The suite covers parsing, the `Bout` invariants, statistics, Elo values
and parameter limits, CLI exit codes, and consistency between the
sample data, JSON schema, README table, and package version. GitHub
Actions runs it on Python 3.11, 3.12, and 3.13, plus Markdown and JSON
CLI smoke tests.

## Limitations

- **Names are not identities.** Normalization merges spelling variants,
  but two different athletes with the same name merge too, and a typo
  creates a new athlete. A production system needs athlete IDs; this
  engine works from plain result exports.
- **Simple Elo.** It ignores score margin (15-0 and 15-14 count the
  same), event strength, and rating uncertainty after few bouts.
  Glicko-2 models uncertainty with rating deviation and would be the
  natural upgrade.
- **Order matters.** Sequential Elo is sensitive to bout order within a
  day; undated bouts are rated before dated ones, and the report warns
  when a file mixes the two.
- **Strength of schedule describes the schedule faced, nothing more.**
  Pre-bout ratings avoid counting a bout's own result, but early
  opponents are all near the initial rating because nobody has a track
  record yet, and the number depends on bout order within a day. It
  explains a record; it does not predict one.
- **No outcome field.** Forfeits, withdrawals, injury stoppages, and
  priority decisions are only visible through the recorded score, so
  they count as whatever the score says.
- **One row is one bout.** Team matches must be expanded into individual
  bouts first, and ratings pool every weapon in a file together (the
  report warns when more than one weapon is present).

## Future work

- Glicko-2 ratings with rating deviation and volatility.
- Score-margin-aware rating updates, evaluated against held-out events
  rather than assumed better.
- Importers for common scoresheet export formats.
- Per-weapon rating lists from a single mixed file.

## Related project

Ethan co-founded [College Fencing Central](https://collegefencingcentral.com),
a platform for NCAA fencing information and meet results. This repository
is a separate, standalone exploration of the bout-statistics and ratings
problems behind platforms like it. It contains no College Fencing
Central code or data, and all sample athletes and events here are
fictional.

## License

MIT. Sample data uses fictional athlete names.
