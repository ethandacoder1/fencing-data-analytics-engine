# Changelog

## Unreleased

- Clarify floating-point rating conservation and handle integer-to-float overflow with a validation error.
- Replace the custom test schema checker with the development-only `jsonschema` validator and retain schema mutation tests.

## 0.3.0

- CSV parsing uses strict quoting: an unterminated quote, junk after a
  closing quote, or an oversized field is a structural error with the
  physical line where the record starts, instead of a guessed parse.
  Empty and duplicate headers (after normalization) are rejected, and a
  row with more fields than the header is an error even if it is blank.
- Unusual scores are flagged with stage-aware warnings (for example a
  pool score above 5 or a tableau score above 15) and kept as recorded,
  rather than accepted silently or rejected outright.
- Strength of schedule now uses each opponent's rating immediately
  before the bout instead of their final rating. Rankings sort by
  unrounded Elo; rounding is display only.
- Rating parameters have documented limits, ratings are checked for
  finiteness after every update, and JSON output refuses non-finite
  numbers.
- Name identity is NFC-normalized, so precomposed and combining-accent
  spellings of a name merge. Accents are not stripped.
- `Bout` optional fields accept `None` for "not recorded" and reject
  other non-string types instead of stringifying them.
- Removed the `core` re-export module; import from `fencing_analytics`
  or its submodules. Removed the College Fencing Central homepage from
  package metadata; the projects are separate.

## 0.2.0

- Split the implementation into focused modules: `models`, `parsing`,
  `ratings`, `analytics`, and `report`. The `core` module still
  re-exports the public API.
- Stricter CSV validation: duplicate headers, extra fields, strict
  YYYY-MM-DD dates, known weapons and stages only, score sanity bound,
  and physical line numbers in every error.
- Name handling preserves deliberate mixed case (for example McDonald)
  while still merging casing and spacing variants into one athlete.
- New report fields: strength of schedule, recent form, pool/tableau
  split, rating history, head-to-head records, date range, events,
  weapons, model parameters, and data-quality warnings.
- CLI: stdin input with `-`, `--initial-rating`, `--k-factor`,
  `--version`, documented exit codes, atomic `--output` writes, and
  one-line errors instead of tracebacks.
- Larger fictional sample data set, a JSON schema for the report, and a
  GitHub Actions test workflow.

## 0.1.0

- Initial release: CSV parsing, per-athlete statistics, sequential Elo
  ratings, and Markdown/JSON reports.
