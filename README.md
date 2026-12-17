# Fencing Data Analytics Engine

[![Tests](https://github.com/ethandacoder1/fencing-data-analytics-engine/actions/workflows/tests.yml/badge.svg)](https://github.com/ethandacoder1/fencing-data-analytics-engine/actions/workflows/tests.yml)

Parse fencing bout results from CSV, validate and clean them, then compute
per-athlete statistics, Elo ratings, rating history, strength of schedule,
recent form, pool/tableau splits, and head-to-head records. A walk-forward
backtest scores how good the pre-bout Elo predictions would have been.
Python 3.11+, standard library only, no runtime dependencies.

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
- **Walk-forward backtesting** (`--backtest`). Each bout is predicted
  from the ratings before it, scored, and only then used to update the
  ratings, so no result leaks into its own prediction. Brier score, log
  loss, accuracy, and calibration buckets are reported against coin
  flip and expanding base rate baselines.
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
fencing-analytics examples/sample_bouts.csv --backtest
fencing-analytics bouts.csv --backtest --backtest-warmup 400 --format json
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
    B --> BT[backtest.py<br/>predict, score, update]
    A --> REP[report.py<br/>build_report]
    R --> REP
    REP --> MD[Markdown]
    REP --> JSON[JSON + schema]
    BT --> MD
    BT --> JSON
    CLI[cli.py] --> P
    CLI --> REP
    CLI --> BT
```

Each module has one job: `models.py` owns the `Bout` invariants,
`parsing.py` turns CSV text into bouts, `ratings.py` is the Elo model,
`analytics.py` is descriptive statistics, `report.py` assembles and
renders, `backtest.py` is the walk-forward evaluation, and `cli.py` is
a thin argparse wrapper. The public API is re-exported from
`fencing_analytics/__init__.py`.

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

## Backtesting

`--backtest` asks a narrow question: if the ratings had been run live,
bout by bout, how good would each pre-bout prediction have been? It
does not show that Elo predicts real fencing. This repository contains
no real bout data, so no such claim is made anywhere in it.

Method, for each bout in chronological order (date order, input order
within a date):

1. **Predict** from the ratings as they stand before the bout. The
   prediction is fencer A's expected score, where A is whoever is in
   the `fencer_a` column. An athlete who has not fenced yet starts at
   the initial rating.
2. **Score** against the actual outcome from A's perspective: 1 for a
   win, 0.5 for a draw (equal scores), 0 for a loss. The A/B listing
   is arbitrary, but the metrics are symmetric: swapping the columns
   turns prediction `p` into `1 - p` and outcome `y` into `1 - y`,
   which leaves every metric unchanged.
3. **Update** both ratings with the usual Elo rule, then move on. The
   update happens strictly after scoring, so a bout's result cannot
   leak into its own prediction and no future bout can affect an
   earlier one.

`--backtest-warmup N` runs the first N chronological bouts through the
rating updates without scoring them, so predictions made with no track
record do not dilute the metrics. Warmup bouts are still only past data
when scoring starts. Choose the warmup, K factor, and every other
setting before looking at the results; adjusting them afterwards to
improve the numbers is tuning on the test set.

Metrics, over the scored bouts only:

- **Brier score**: mean of `(p - y) ** 2`. Lower is better.
- **Log loss**: mean of `-(y * log(p) + (1 - y) * log(1 - p))`,
  natural log. Lower is better, and confident wrong predictions are
  punished heavily. Predictions are clipped to `[1e-15, 1 - 1e-15]`
  for this metric only, because an extreme rating gap can produce an
  expected score of exactly 0 or 1 in floating point and `log(0)` is
  undefined. Clipping caps one bout's penalty at about 34.5 instead of
  infinity.
- **Accuracy**: 1 when the favorite (the fencer on the winning side of
  0.5) wins, 0 when the favorite loses, and 0.5 credit for a draw or
  when there is no favorite (`p` exactly 0.5, meaning equal pre-bout
  ratings). Half credit is a stated convention, chosen so the coin
  flip baseline scores exactly 0.5 and every bout counts.
- **Calibration buckets**: scored predictions grouped into ten ranges
  (0.0 to under 0.1, and so on, with 1.0 included in the last range),
  comparing mean predicted with mean actual in each. A calibrated
  model has the two means close in every bucket with enough bouts:
  predictions near 0.7 should come true about 70 percent of the time.
  Small buckets are noisy and prove little.

Two baselines are scored on exactly the same bouts. The **coin flip**
predicts 0.5 every time. The **expanding base rate** predicts A's mean
outcome over all earlier bouts, with one pseudo-win and one
pseudo-loss added (`(sum + 1) / (count + 2)`) so it starts at 0.5 and
is never exactly 0 or 1. Because the A/B column order is arbitrary,
the base rate mostly detects listing bias, such as a scoresheet that
tends to list the winner first. It exists so that bias cannot be
mistaken for rating skill. A base rate computed over the whole file
would leak future outcomes into earlier predictions, so it is not
offered.

As a library:

```python
from fencing_analytics import backtest_bouts, load_bouts

result = backtest_bouts(load_bouts("examples/sample_bouts.csv"), warmup=0)
print(result.elo.brier_score, result.coin_flip.brier_score)
print(result.predictions[0].predicted)  # 0.5: no track record yet
```

The JSON backtest output includes every per-bout prediction with the
pre-bout ratings, so the metrics can be re-scored independently. The
Markdown output shows the metrics and calibration tables only.

### Illustrative result on the fictional sample

`fencing-analytics examples/sample_bouts.csv --backtest`, all 25
fictional bouts scored, no warmup:

| Model | Brier score | Log loss | Accuracy |
|---|---:|---:|---:|
| Elo (pre-bout) | 0.2292 | 0.6712 | 0.4800 |
| Coin flip (always 0.5) | 0.2400 | 0.6931 | 0.5000 |
| Expanding base rate | 0.0687 | 0.3061 | 0.9200 |

Read this as a demonstration of the output, not as evidence. Twenty
five invented bouts cannot validate anything. Elo's Brier score and
log loss are slightly better than the coin flip while its accuracy is
slightly worse, which is what noise at this sample size looks like.
The base rate looks excellent for an uninteresting reason: the sample
rows happen to list the winner as fencer A in 23 of 25 bouts (one B
win, one draw), so predicting "A usually wins" is nearly always right.
That is listing bias in how the fictional file was written, and
catching exactly this is why the base rate baseline is reported. The
calibration buckets are likewise dominated by A almost always winning.

### Synthetic validation with known ground truth

`experiments/synthetic_backtest.py` invents a league where the truth
is known, then checks whether the backtest recovers it. Forty
fictional athletes get hidden latent strengths drawn from a normal
distribution centered at 1500 with standard deviation 200. Two
thousand bouts are generated with fixed seed 42: pairs are picked at
random (so the `fencer_a` column carries no information) and the
winner is drawn with probability given by the Elo expected score
formula applied to the hidden strengths. The backtest sees only the
recorded bouts, never the hidden strengths.

```bash
python experiments/synthetic_backtest.py
python experiments/synthetic_backtest.py --output-csv /tmp/synthetic.csv
python -m fencing_analytics /tmp/synthetic.csv --backtest --backtest-warmup 400
```

With the first 400 bouts as warmup and 1600 scored:

| Model | Brier score | Log loss | Accuracy |
|---|---:|---:|---:|
| Elo (pre-bout) | 0.1900 | 0.5607 | 0.7150 |
| Coin flip (always 0.5) | 0.2500 | 0.6931 | 0.5000 |
| Expanding base rate | 0.2504 | 0.6939 | 0.4984 |

Scoring all 2000 bouts with no warmup gives Elo Brier 0.1951, log loss
0.5728, and accuracy 0.7105, slightly worse because early predictions
have little track record behind them. The final Elo ratings correlate
0.9442 with the hidden latent strengths, and the calibration buckets
track reasonably (for example, predictions in the 0.7 to 0.8 range
average 0.7481 predicted against 0.7692 actual). The CLI also flags 4
exact duplicate rows in the generated file, because generated rematches
can repeat a score on the same day; they are kept, as the warning says.

What this proves is limited and worth stating plainly. It proves the
implementation works: when a signal of this shape exists, pre-bout
predictions beat guessing by a wide margin and the ratings recover the
hidden ordering. It does not prove Elo predicts real fencing, because
the data was generated with the same expected-score curve the model
assumes, so recovery is partly built in. Real strengths drift over a
season, pool bouts to 5 and tableau bouts to 15 may not behave the
same, and real win probabilities may not follow this curve at all.

### What a real backtest would require

- **Permission and a citable source** for historical results, with the
  license or terms checked before any data is committed or published.
- **Stable athlete IDs**, not just names, so two athletes who share a
  name do not merge and one athlete's spelling variants do not split.
- **Completed individual bouts only**, in true chronological order,
  with forfeits, withdrawals, and priority decisions recorded as
  outcomes rather than inferred from a tied score.
- **A held-out test period**: ratings and any settings (K factor,
  warmup, initial rating) fixed using earlier data, then scored once
  on later bouts, ideally whole future events or seasons. No tuning on
  the test set, and no re-running with tweaks until the numbers look
  good.
- **Enough bouts** for the metrics and calibration buckets to mean
  something, with uncertainty reported (for example across seasons)
  rather than a single point estimate.
- **Weapon and stage handled deliberately**: separate rating lists per
  weapon, and pool vs tableau either separated or shown not to matter.
- **The same baselines**: coin flip and a leakage-free base rate, so
  listing bias and home-listing conventions cannot pose as skill.

Until data like that is available, the backtest here is a validated
measuring instrument pointed at fictional and synthetic data. No
College Fencing Central code or data is used in it; see Related
project below.

## Tests

The schema tests use `jsonschema` as a development-only dependency.

```bash
python -m pip install ".[dev]"
python -m unittest discover -s tests -v
```

The suite covers parsing, the `Bout` invariants, statistics, Elo values
and parameter limits, backtest metric math, calibration, warmup,
no-leakage ordering, the synthetic recovery check, CLI exit codes, and
consistency between the sample data, JSON schema, README table, and
package version. GitHub Actions runs it on Python 3.11, 3.12, and
3.13, plus Markdown and JSON CLI smoke tests.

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
- **The backtest has only fictional and synthetic data to run on.**
  The sample is 25 invented bouts with winner-first listing bias, and
  the simulation generates winners with the same curve the model
  assumes. Neither says anything about real fencing. The Backtesting
  section lists what a real held-out backtest would require.
- **No outcome field.** Forfeits, withdrawals, injury stoppages, and
  priority decisions are only visible through the recorded score, so
  they count as whatever the score says.
- **One row is one bout.** Team matches must be expanded into individual
  bouts first, and ratings pool every weapon in a file together (the
  report warns when more than one weapon is present).

## Future work

- Glicko-2 ratings with rating deviation and volatility.
- A real held-out backtest, if historical bout data with stable
  athlete IDs can be obtained with permission to use and cite it.
- Score-margin-aware rating updates, evaluated with the walk-forward
  backtest on held-out events rather than assumed better.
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
