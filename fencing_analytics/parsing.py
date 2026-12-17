"""CSV parsing and validation for bout results.

Required columns: ``fencer_a``, ``fencer_b``, ``score_a``, ``score_b``.
Optional columns: ``date`` (YYYY-MM-DD), ``weapon``, ``event``, ``stage``.
Unknown extra columns are ignored if they have a header name, but every
column must have one: empty or duplicate headers are structural errors,
because they make column alignment ambiguous.

Two kinds of failure, handled differently:

- Recoverable row errors (a bad score, an impossible date, an unknown
  weapon, a row with more fields than the header) are collected across
  the whole file and reported together with physical line numbers, so a
  messy export can be fixed in one pass.
- Structural errors (malformed quoting, an oversized field, a broken
  header) abort parsing immediately. After malformed quoting the row
  boundaries cannot be trusted, so collecting further "row errors" would
  report line numbers that do not correspond to real rows. Row errors
  collected before the structural error are still included.

The header must be the first row. Blank lines after the header are
skipped, but a row with more fields than the header is an error even if
every field is blank, because the extra field means the export shifted.
"""
from __future__ import annotations

import csv
import io
import re
import unicodedata
from dataclasses import replace
from datetime import date
from pathlib import Path

from .models import (
    MAX_SCORE,
    Bout,
    BoutDataError,
    clean_name,
    name_key,
    normalize_stage,
    normalize_weapon,
    preferred_display,
)

REQUIRED_COLUMNS = ("fencer_a", "fencer_b", "score_a", "score_b")
OPTIONAL_COLUMNS = ("date", "weapon", "event", "stage")

_SCORE_PATTERN = re.compile(r"[0-9]+")
_DATE_PATTERN = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")


class _CountingLines:
    """Feed lines to the csv reader while tracking physical line numbers.

    ``reader.line_num`` is only updated after a record parses cleanly, so
    when ``csv.Error`` is raised it still points at the previous record,
    and blank lines skipped by ``DictReader`` make it drift further.
    Counting the lines actually fed to the reader gives the physical
    line where the malformed record starts.
    """

    def __init__(self, text: str):
        # newline="" leaves line endings untouched so the csv module sees
        # the original CRLF or CR endings and handles them itself, as the
        # csv documentation requires for files opened with newline="".
        self._lines = iter(io.StringIO(text, newline=""))
        self._fed = 0
        self._since_mark: list[tuple[int, str]] = []

    def __iter__(self) -> "_CountingLines":
        return self

    def __next__(self) -> str:
        line = next(self._lines)
        self._fed += 1
        self._since_mark.append((self._fed, line))
        return line

    def mark(self) -> None:
        """Start tracking lines for the next record."""
        self._since_mark.clear()

    def record_start(self) -> int:
        """Physical line where the record being read started.

        Blank lines fed since the mark were skipped by ``DictReader``
        before the record began, so the first non-blank line is the
        record's first line.
        """
        for number, line in self._since_mark:
            if line.strip("\r\n"):
                return number
        return self._fed or 1


def _parse_score(value: str, row: int, column: str, errors: list[str]) -> int | None:
    text = value.strip()
    if not text:
        errors.append(f"row {row}: {column} is required")
        return None
    # ASCII digits only, no sign or decimal point. Leading zeros are
    # accepted ("05" is 5), matching how scoresheets pad scores.
    if not _SCORE_PATTERN.fullmatch(text):
        errors.append(
            f"row {row}: {column} must be a whole number with no sign or "
            f"decimal point, got {value!r}"
        )
        return None
    # Check length before int() so an absurd digit string is a clean
    # validation error, not a crash inside Python's int conversion limit.
    # Leading zeros do not count toward the length, so "005" is still 5
    # and a long run of zeros is still 0.
    digits = text.lstrip("0") or "0"
    if len(digits) > 2 or int(digits) > MAX_SCORE:
        errors.append(f"row {row}: {column} must be between 0 and {MAX_SCORE}, got {value!r}")
        return None
    return int(digits)


def _parse_date(value: str, row: int, errors: list[str]) -> date | None:
    text = value.strip()
    if not text:
        return None
    # Strict shape first: date.fromisoformat also accepts forms such as
    # 20261107 and week dates, which the documented format does not allow.
    if not _DATE_PATTERN.fullmatch(text):
        errors.append(f"row {row}: date must be YYYY-MM-DD, got {value!r}")
        return None
    try:
        return date.fromisoformat(text)
    except ValueError:
        errors.append(f"row {row}: date is not a real calendar date, got {value!r}")
        return None


def _validated_headers(raw_fieldnames: list[str] | None) -> list[str]:
    """Normalize and validate the header row, or raise ``BoutDataError``.

    Header names are stripped, lowercased, and NFC-normalized, so
    ``" Fencer_A "`` and ``"fencer_a"`` are the same column, and two
    headers that normalize to the same name are duplicates. Every column
    needs a non-empty header, including columns that will be ignored.
    """
    if not raw_fieldnames or not any(name and name.strip() for name in raw_fieldnames):
        raise BoutDataError(["CSV has no header row (the header must be the first row)"])
    headers = [
        unicodedata.normalize("NFC", (name or "").strip().lower().lstrip("\ufeff"))
        for name in raw_fieldnames
    ]
    if any(unicodedata.category(char) == "Cc" for name in headers for char in name):
        raise BoutDataError(["CSV header contains control characters"])
    empty = [str(index + 1) for index, name in enumerate(headers) if not name]
    if empty:
        raise BoutDataError(
            [
                "empty column header at position(s) "
                + ", ".join(empty)
                + "; every column needs a header name (check for a trailing comma)"
            ]
        )
    duplicates = sorted({name for name in headers if headers.count(name) > 1})
    if duplicates:
        raise BoutDataError(
            [f"duplicate column(s) in header: {', '.join(duplicates)}"]
        )
    missing = [column for column in REQUIRED_COLUMNS if column not in headers]
    if missing:
        raise BoutDataError(
            [
                f"missing required column(s): {', '.join(missing)} "
                f"(found: {', '.join(headers)})"
            ]
        )
    return headers


def parse_bouts(csv_text: str) -> list[Bout]:
    """Parse and clean bout rows, collecting all validation errors.

    Raises :class:`BoutDataError` listing every problem found. Returns
    bouts in file order; ordering for ratings is applied later.
    """
    if not isinstance(csv_text, str):
        raise BoutDataError([f"CSV input must be text, got {type(csv_text).__name__}"])
    # A byte-order mark is common in spreadsheet exports. load_bouts strips
    # it via utf-8-sig, but parse_bouts accepts raw text too.
    lines = _CountingLines(csv_text.removeprefix("\ufeff"))
    # strict=True turns malformed quoting (an unterminated quote, junk
    # after a closing quote) into csv.Error instead of silently guessing
    # where the field was meant to end.
    reader = csv.DictReader(lines, strict=True)
    try:
        raw_fieldnames = reader.fieldnames
    except csv.Error as exc:
        raise BoutDataError(
            [f"row {lines.record_start()}: malformed CSV: {exc}"]
        ) from None
    headers = _validated_headers(raw_fieldnames)
    # From here on row dicts use the validated normalized names directly.
    reader.fieldnames = headers

    bouts: list[Bout] = []
    errors: list[str] = []
    while True:
        lines.mark()
        try:
            raw = next(reader)
        except StopIteration:
            break
        except csv.Error as exc:
            # Structural: row boundaries after this point are unreliable,
            # so stop here and report what was found up to this record.
            errors.append(f"row {lines.record_start()}: malformed CSV: {exc}")
            raise BoutDataError(errors) from None
        # line_num is the physical line where this record ends, which
        # stays correct with blank lines and quoted fields that contain
        # newlines.
        row_number = reader.line_num
        extra = raw.pop(None, None)
        # Checked before the blank-row skip: a row with more fields than
        # the header is a structural problem even if every field is
        # blank, because the extra field means the export shifted.
        if extra is not None:
            errors.append(
                f"row {row_number}: expected {len(headers)} fields, "
                f"found {len(headers) + len(extra)} (check for an unquoted comma)"
            )
            continue
        row = {key: (value or "") for key, value in raw.items()}
        if not any(value.strip() for value in row.values()):
            continue  # Blank lines are skipped, not errors.

        row_errors: list[str] = []
        name_a = name_b = ""
        for column in ("fencer_a", "fencer_b"):
            try:
                cleaned = clean_name(row[column])
            except ValueError as exc:
                row_errors.append(f"row {row_number}: {column}: {exc}")
            else:
                if column == "fencer_a":
                    name_a = cleaned
                else:
                    name_b = cleaned
        if not name_a and not row["fencer_a"].strip():
            row_errors.append(f"row {row_number}: fencer_a is required")
        if not name_b and not row["fencer_b"].strip():
            row_errors.append(f"row {row_number}: fencer_b is required")
        if name_a and name_b and name_key(name_a) == name_key(name_b):
            row_errors.append(
                f"row {row_number}: a fencer cannot fence themselves ({name_a})"
            )
        score_a = _parse_score(row["score_a"], row_number, "score_a", row_errors)
        score_b = _parse_score(row["score_b"], row_number, "score_b", row_errors)
        bout_date = _parse_date(row.get("date", ""), row_number, row_errors)
        weapon = stage = ""
        for column, normalize in (("weapon", normalize_weapon), ("stage", normalize_stage)):
            try:
                cleaned = normalize(row.get(column, ""))
            except ValueError as exc:
                row_errors.append(f"row {row_number}: {exc}")
            else:
                if column == "weapon":
                    weapon = cleaned
                else:
                    stage = cleaned
        if row_errors or score_a is None or score_b is None:
            errors.extend(row_errors)
            continue
        try:
            bouts.append(
                Bout(
                    fencer_a=name_a,
                    fencer_b=name_b,
                    score_a=score_a,
                    score_b=score_b,
                    date=bout_date,
                    weapon=weapon,
                    event=row.get("event", ""),
                    stage=stage,
                )
            )
        except ValueError as exc:  # e.g. an over-long name
            errors.append(f"row {row_number}: {exc}")

    if errors:
        raise BoutDataError(errors)
    if not bouts:
        raise BoutDataError(["CSV contains no bout rows (header only or all blank)"])
    return _unify_display_names(bouts)


def _unify_display_names(bouts: list[Bout]) -> list[Bout]:
    """Give every spelling variant of an athlete one display name."""
    variants: dict[str, list[str]] = {}
    for bout in bouts:
        for name in (bout.fencer_a, bout.fencer_b):
            seen = variants.setdefault(name_key(name), [])
            if name not in seen:
                seen.append(name)
    display = {key: preferred_display(names) for key, names in variants.items()}
    return [
        replace(
            bout,
            fencer_a=display[name_key(bout.fencer_a)],
            fencer_b=display[name_key(bout.fencer_b)],
        )
        for bout in bouts
    ]


def load_bouts(path: str | Path) -> list[Bout]:
    """Read a CSV file (UTF-8, byte-order mark tolerated) and parse it.

    The file is opened with ``newline=""`` so the csv module handles the
    original line endings (LF, CRLF, or CR) itself. ``OSError`` and
    ``UnicodeDecodeError`` propagate to the caller; the CLI turns them
    into a one-line error instead of a traceback.
    """
    with Path(path).open(encoding="utf-8-sig", newline="") as handle:
        return parse_bouts(handle.read())
