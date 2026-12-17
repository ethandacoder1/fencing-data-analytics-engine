import json
import math
import tempfile
import unittest
from datetime import date, datetime
from pathlib import Path

from fencing_analytics import (
    Bout, BoutDataError, athlete_statistics, build_report, clean_name,
    elo_history, elo_ratings, expected_score, head_to_head, load_bouts,
    name_key, parse_bouts, report_to_markdown, strength_of_schedule,
)
from fencing_analytics.ratings import _finite_rating

HEADER = "fencer_a,fencer_b,score_a,score_b\n"
CSV = """date,fencer_a,fencer_b,score_a,score_b,weapon,stage
2026-11-07, alex  rivers ,Sam Carter,5,3,EPEE,pool
2026-11-07,Sam Carter,Alex Rivers,5,5,epee,pool
2026-11-08,Alex Rivers,Sam Carter,15,11,épée,DE
"""


def errors_of(text):
    try:
        parse_bouts(text)
    except BoutDataError as exc:
        return exc.errors
    raise AssertionError("expected BoutDataError")


class ParseTests(unittest.TestCase):
    def test_cleaning_normalizes_names_weapon_and_stage(self):
        bouts = parse_bouts(CSV)
        self.assertEqual(bouts[0].fencer_a, "Alex Rivers")
        self.assertEqual(bouts[0].weapon, "epee")
        self.assertEqual(bouts[2].weapon, "epee")  # accented spelling
        self.assertEqual(bouts[2].stage, "tableau")  # DE alias
        self.assertEqual(bouts[0].winner, "Alex Rivers")
        self.assertIsNone(bouts[1].winner)

    def test_mixed_case_names_preserved_and_variants_merged(self):
        bouts = parse_bouts(
            HEADER + "MCDONALD,Sam Carter,5,3\nMcDonald, sam  carter ,5,2\n"
        )
        self.assertEqual([b.fencer_a for b in bouts], ["McDonald", "McDonald"])
        stats = athlete_statistics(bouts)
        self.assertEqual(set(stats), {"McDonald", "Sam Carter"})
        self.assertEqual(stats["McDonald"]["wins"], 2)

    def test_header_case_and_spacing_and_bom(self):
        bouts = parse_bouts("\ufeff Fencer_A ,FENCER_B,score_a,score_b\nA,B,5,3\n")
        self.assertEqual(len(bouts), 1)

    def test_quoted_commas_and_crlf(self):
        text = 'fencer_a,fencer_b,score_a,score_b,event\r\nA,B,5,3,"Open, Day 1"\r\n'
        self.assertEqual(parse_bouts(text)[0].event, "Open, Day 1")

    def test_missing_column_names_found_columns(self):
        errors = errors_of("fencer_a,fencer_b\nA,B\n")
        self.assertIn("score_a", errors[0])
        self.assertIn("found: fencer_a, fencer_b", errors[0])

    def test_duplicate_header_rejected(self):
        errors = errors_of("fencer_a,fencer_a,fencer_b,score_a,score_b\nA,Z,B,5,3\n")
        self.assertIn("duplicate column", errors[0])

    def test_extra_fields_rejected(self):
        errors = errors_of(HEADER + "A,B,5,3,EXTRA\n")
        self.assertIn("expected 4 fields, found 5", errors[0])

    def test_missing_trailing_fields_reported_per_field(self):
        errors = errors_of(HEADER + "A,B\n")
        self.assertTrue(any("score_a is required" in e for e in errors))
        self.assertTrue(any("score_b is required" in e for e in errors))

    def test_empty_inputs(self):
        for text in ("", "   \n", HEADER, HEADER + "\n\n"):
            with self.subTest(text=text):
                self.assertTrue(errors_of(text))

    def test_blank_lines_skipped_and_line_numbers_are_physical(self):
        errors = errors_of(HEADER + "A,B,5,3\n\n\nC,D,x,3\n")
        self.assertIn("row 5", errors[0])

    def test_all_row_errors_collected(self):
        errors = errors_of(HEADER + "A,B,x,3\nA,A,5,3\n,B,5,3\n")
        self.assertEqual(len(errors), 3)

    def test_self_bout_case_variant(self):
        errors = errors_of(HEADER + "Alex Rivers,ALEX  RIVERS,5,3\n")
        self.assertIn("cannot fence themselves", errors[0])

    def test_invalid_scores(self):
        for score in ("-1", "5.0", "+5", "five", "100", "9" * 5000, ""):
            with self.subTest(score=score[:10]):
                errors = errors_of(HEADER + f"A,B,{score},3\n")
                self.assertIn("score_a", errors[0])

    def test_leading_zero_score_accepted(self):
        self.assertEqual(parse_bouts(HEADER + "A,B,05,03\n")[0].score_a, 5)

    def test_strict_dates(self):
        head = "date,fencer_a,fencer_b,score_a,score_b\n"
        for bad in ("20261107", "2026-W45-6", "11/07/2026", "2026-02-30"):
            with self.subTest(bad=bad):
                self.assertIn("date", errors_of(head + f"{bad},A,B,5,3\n")[0])
        bout = parse_bouts(head + "2026-11-07,A,B,5,3\n")[0]
        self.assertEqual(bout.date, date(2026, 11, 7))

    def test_unknown_weapon_and_stage_rejected_aliases_accepted(self):
        head = "fencer_a,fencer_b,score_a,score_b,weapon,stage\n"
        self.assertIn("weapon", errors_of(head + "A,B,5,3,banana,pool\n")[0])
        self.assertIn("stage", errors_of(head + "A,B,5,3,epee,semifinal\n")[0])
        bout = parse_bouts(head + "A,B,5,3,Saber,knockout\n")[0]
        self.assertEqual((bout.weapon, bout.stage), ("sabre", "tableau"))

    def test_unknown_extra_column_ignored(self):
        text = "fencer_a,fencer_b,score_a,score_b,referee\nA,B,5,3,Jo\n"
        self.assertEqual(len(parse_bouts(text)), 1)

    def test_value_in_unnamed_column_rejected(self):
        # An unnamed column is rejected at the header, before any row is
        # read, whether or not its cells contain values.
        for row in ("A,B,5,3,x\n", "A,B,5,3,\n"):
            with self.subTest(row=row):
                errors = errors_of("fencer_a,fencer_b,score_a,score_b,\n" + row)
                self.assertIn("empty column header at position(s) 5", errors[0])

    def test_overlong_name_rejected_with_row_number(self):
        errors = errors_of(HEADER + "A" * 101 + ",B,5,3\n")
        self.assertIn("row 2", errors[0])

    def test_missing_second_fencer_named(self):
        errors = errors_of(HEADER + "A,,5,3\n")
        self.assertIn("fencer_b is required", errors[0])


class BoutModelTests(unittest.TestCase):
    def test_direct_construction_validates(self):
        with self.assertRaises(ValueError):
            Bout("A", "a", 5, 3)  # self-bout after cleaning
        with self.assertRaises(ValueError):
            Bout("A", "B", -1, 3)
        with self.assertRaises(ValueError):
            Bout("A", "B", True, 3)  # bool is not a score
        with self.assertRaises(ValueError):
            Bout("A", "B", 5.0, 3)
        with self.assertRaises(ValueError):
            Bout("", "B", 5, 3)
        with self.assertRaises(ValueError):
            Bout("A", "B", 5, 3, date=datetime(2026, 11, 7, 12, 0))
        with self.assertRaises(ValueError):
            Bout("A", "B", 5, 3, weapon="banana")

    def test_result_for(self):
        bout = Bout("A", "B", 5, 3)
        self.assertEqual((bout.result_for("a"), bout.result_for("B")), ("W", "L"))
        with self.assertRaises(ValueError):
            bout.result_for("C")


class StatisticsTests(unittest.TestCase):
    def setUp(self):
        self.bouts = parse_bouts(CSV)

    def test_statistics_and_stage_split_and_form(self):
        stats = athlete_statistics(self.bouts)["Alex Rivers"]
        self.assertEqual((stats["wins"], stats["losses"], stats["ties"]), (2, 0, 1))
        self.assertEqual(stats["indicator"], 6)
        self.assertEqual(stats["win_rate"], round(2 / 3, 4))
        self.assertEqual(stats["average_margin"], 2.0)
        self.assertEqual(stats["form"], "WTW")
        self.assertEqual(stats["stage_records"]["pool"]["wins"], 1)
        self.assertEqual(stats["stage_records"]["tableau"]["wins"], 1)

    def test_form_is_chronological_not_input_order(self):
        text = (
            "date,fencer_a,fencer_b,score_a,score_b\n"
            "2026-12-01,A,B,5,3\n2026-11-01,A,B,3,5\n"
        )
        self.assertEqual(athlete_statistics(parse_bouts(text))["A"]["form"], "LW")

    def test_form_capped_at_five(self):
        bouts = [Bout("A", "B", 5, 3) for _ in range(7)]
        self.assertEqual(athlete_statistics(bouts)["A"]["form"], "WWWWW")

    def test_head_to_head_orientation_and_touches(self):
        matchups = head_to_head(self.bouts)
        self.assertEqual(len(matchups), 1)
        matchup = matchups[0]
        self.assertEqual((matchup["athlete_a"], matchup["athlete_b"]),
                         ("Alex Rivers", "Sam Carter"))
        self.assertEqual(
            (matchup["bouts"], matchup["wins_a"], matchup["wins_b"], matchup["ties"]),
            (3, 2, 0, 1),
        )
        self.assertEqual((matchup["touches_a"], matchup["touches_b"]), (25, 19))

    def test_strength_of_schedule_uses_pre_bout_opponent_ratings(self):
        schedule = strength_of_schedule(self.bouts)
        # Alex faced Sam three times. Sam's ratings immediately before
        # those bouts were 1500, 1484 (after losing the first), and about
        # 1485.5 (after the tie). The mean is 1489.8, not Sam's final
        # rating of 1470.8, which includes the last loss to Alex.
        self.assertEqual(schedule["Alex Rivers"], 1489.8)
        self.assertEqual(schedule["Sam Carter"], 1510.2)
        self.assertNotEqual(
            schedule["Alex Rivers"], elo_ratings(self.bouts)["Sam Carter"]
        )

    def test_strength_of_schedule_first_bout_is_initial_rating(self):
        schedule = strength_of_schedule([Bout("A", "B", 5, 3)], initial=1200)
        self.assertEqual(schedule, {"A": 1200.0, "B": 1200.0})

    def test_strength_of_schedule_follows_model_parameters(self):
        schedule = strength_of_schedule(self.bouts, initial=1000, k_factor=10)
        self.assertEqual(schedule["Alex Rivers"], 996.7)


class EloTests(unittest.TestCase):
    def setUp(self):
        self.bouts = parse_bouts(CSV)

    def test_expected_score_known_values(self):
        self.assertAlmostEqual(expected_score(1500, 1500), 0.5)
        self.assertAlmostEqual(expected_score(1900, 1500), 10 / 11, places=10)
        self.assertAlmostEqual(expected_score(1500, 1900), 1 / 11, places=10)

    def test_expected_score_extreme_gap_does_not_overflow(self):
        self.assertAlmostEqual(expected_score(0, 1_000_000), 0.0)
        self.assertAlmostEqual(expected_score(1_000_000, 0), 1.0)

    def test_first_bout_between_equals_moves_half_k(self):
        ratings = elo_ratings([Bout("A", "B", 5, 3)])
        self.assertEqual(ratings, {"A": 1516.0, "B": 1484.0})

    def test_tie_between_equals_moves_nothing(self):
        self.assertEqual(elo_ratings([Bout("A", "B", 4, 4)]), {"A": 1500.0, "B": 1500.0})

    def test_upset_gains_more_than_expected_win(self):
        # A loses first, so A is the underdog in the rematch.
        bouts = [Bout("A", "B", 3, 5), Bout("A", "B", 5, 3)]
        history = elo_history(bouts)["A"]
        self.assertGreater(history[1]["elo_after"] - history[0]["elo_after"], 16.0)

    def test_zero_sum_and_determinism(self):
        ratings = elo_ratings(self.bouts)
        self.assertAlmostEqual(sum(ratings.values()), 3000, delta=0.2)
        self.assertEqual(ratings, elo_ratings(self.bouts))

    def test_date_order_beats_input_order(self):
        text = (
            "date,fencer_a,fencer_b,score_a,score_b\n"
            "2026-12-01,A,B,5,3\n2026-11-01,B,A,5,3\n"
        )
        history = elo_history(parse_bouts(text))["A"]
        self.assertEqual([point["result"] for point in history], ["L", "W"])
        self.assertEqual(history[0]["date"], "2026-11-01")

    def test_history_shape_and_final_matches_ratings(self):
        history = elo_history(self.bouts)
        self.assertEqual(len(history["Alex Rivers"]), 3)
        self.assertEqual(
            history["Alex Rivers"][-1]["elo_after"],
            elo_ratings(self.bouts)["Alex Rivers"],
        )

    def test_invalid_parameters(self):
        for kwargs in ({"k_factor": 0}, {"k_factor": -1},
                       {"k_factor": math.inf}, {"initial": math.nan}):
            with self.subTest(kwargs=kwargs):
                with self.assertRaises(ValueError):
                    elo_ratings(self.bouts, **kwargs)

    def test_custom_initial_and_k(self):
        ratings = elo_ratings([Bout("A", "B", 5, 3)], initial=1000, k_factor=10)
        self.assertEqual(ratings, {"A": 1005.0, "B": 995.0})


class ReportTests(unittest.TestCase):
    def test_report_shape_and_ranking(self):
        report = build_report(parse_bouts(CSV))
        self.assertEqual(report["schema_version"], 1)
        self.assertEqual(report["bout_count"], 3)
        self.assertEqual(report["athletes"][0]["name"], "Alex Rivers")
        self.assertEqual(report["date_range"],
                         {"first": "2026-11-07", "last": "2026-11-08"})
        # The fixture's 5-5 pool tie is kept but flagged: a tie at the
        # winning target may be missing the priority winner.
        self.assertEqual(len(report["warnings"]), 1)
        self.assertIn("tied at or above", report["warnings"][0])
        self.assertEqual(len(report["head_to_head"]), 1)

    def test_empty_bout_list_rejected(self):
        with self.assertRaises(ValueError):
            build_report([])

    def test_duplicate_rows_warned_not_dropped(self):
        report = build_report(parse_bouts(HEADER + "A,B,5,3\nB,A,3,5\n"))
        self.assertEqual(report["bout_count"], 2)
        self.assertTrue(any("duplicate" in w for w in report["warnings"]))

    def test_mixed_dates_and_weapons_warned(self):
        text = (
            "date,fencer_a,fencer_b,score_a,score_b,weapon\n"
            "2026-11-07,A,B,5,3,epee\n,B,A,5,3,foil\n"
        )
        warnings = build_report(parse_bouts(text))["warnings"]
        self.assertTrue(any("no date" in w for w in warnings))
        self.assertTrue(any("multiple weapons" in w for w in warnings))

    def test_markdown_escapes_pipes_in_names(self):
        report = build_report([Bout("Ann | Ace", "Bob", 5, 3)])
        markdown = report_to_markdown(report)
        self.assertIn(r"Ann \| Ace", markdown)
        self.assertIn("## Head-to-head", markdown)

    def test_markdown_omits_stage_section_without_stage_data(self):
        markdown = report_to_markdown(build_report([Bout("A", "B", 5, 3)]))
        self.assertNotIn("Pool and tableau", markdown)

    def test_markdown_includes_warnings_section(self):
        report = build_report(parse_bouts(HEADER + "A,B,5,3\nA,B,5,3\n"))
        markdown = report_to_markdown(report)
        self.assertIn("## Warnings", markdown)
        self.assertIn("duplicate", markdown)


class StrictCsvTests(unittest.TestCase):
    """F01: malformed quoting is structural, with the physical line."""

    def test_unterminated_quote(self):
        errors = errors_of(HEADER + '"A,B,5,3\n')
        self.assertEqual(len(errors), 1)
        self.assertIn("row 2: malformed CSV", errors[0])
        self.assertIn("unexpected end of data", errors[0])

    def test_unterminated_quote_reports_record_start_after_blank_lines(self):
        errors = errors_of(HEADER + "A,B,5,3\n\n\"C,D,5,3\nE,F,5,3\n")
        self.assertIn("row 4: malformed CSV", errors[0])

    def test_characters_after_closing_quote(self):
        errors = errors_of(HEADER + '"A"x,B,5,3\n')
        self.assertIn("row 2: malformed CSV", errors[0])
        self.assertIn("expected after", errors[0])

    def test_characters_after_closing_quote_after_blank_lines(self):
        errors = errors_of(HEADER + '\n\n"A"x,B,5,3\n')
        self.assertIn("row 4: malformed CSV", errors[0])

    def test_oversized_field(self):
        errors = errors_of(HEADER + "A" * 200_000 + ",B,5,3\n")
        self.assertIn("row 2: malformed CSV", errors[0])
        self.assertIn("field larger than field limit", errors[0])

    def test_malformed_header(self):
        errors = errors_of('"fencer_a,fencer_b,score_a,score_b\nA,B,5,3\n')
        self.assertIn("row 1: malformed CSV", errors[0])

    def test_structural_error_aborts_but_keeps_prior_row_errors(self):
        # The bad score on row 2 is recoverable and collected. The
        # malformed row 3 aborts parsing, so the bad score on row 4 is
        # never reported: row boundaries after it cannot be trusted.
        errors = errors_of(HEADER + 'A,B,x,3\n"C,D,5,3\nE,F,y,3\n')
        self.assertEqual(len(errors), 2)
        self.assertIn("row 2", errors[0])
        self.assertIn("row 3: malformed CSV", errors[1])

    def test_bare_cr_line_endings(self):
        text = "fencer_a,fencer_b,score_a,score_b\rA,B,5,3\rC,D,5,2\r"
        self.assertEqual(len(parse_bouts(text)), 2)

    def test_load_bouts_bare_cr_and_crlf_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            for name, data in (
                ("cr.csv", b"fencer_a,fencer_b,score_a,score_b\rA,B,5,3\r"),
                ("crlf.csv", b"fencer_a,fencer_b,score_a,score_b\r\nA,B,5,3\r\n"),
            ):
                path = Path(tmp) / name
                path.write_bytes(data)
                with self.subTest(name=name):
                    self.assertEqual(len(load_bouts(path)), 1)

    def test_non_text_input_rejected_cleanly(self):
        with self.assertRaises(BoutDataError):
            parse_bouts(b"fencer_a,fencer_b,score_a,score_b\nA,B,5,3\n")


class HeaderAndExtraFieldTests(unittest.TestCase):
    """F05: empty/duplicate headers and extra fields are structural."""

    def test_empty_header_positions(self):
        cases = {
            "fencer_a,,score_a,score_b,fencer_b\n": "position(s) 2",
            "fencer_a,fencer_b,score_a,score_b,  \n": "position(s) 5",
            ",fencer_a,fencer_b,score_a,score_b\n": "position(s) 1",
        }
        for header, expected in cases.items():
            with self.subTest(header=header):
                errors = errors_of(header + "A,B,5,3,x\n")
                self.assertIn("empty column header", errors[0])
                self.assertIn(expected, errors[0])

    def test_duplicate_header_after_normalization(self):
        errors = errors_of("Fencer_A, fencer_a ,fencer_b,score_a,score_b\nA,Z,B,5,3\n")
        self.assertIn("duplicate column(s) in header: fencer_a", errors[0])

    def test_duplicate_unknown_column_rejected(self):
        text = "fencer_a,fencer_b,score_a,score_b,referee,Referee\nA,B,5,3,Jo,Al\n"
        self.assertIn("duplicate column", errors_of(text)[0])

    def test_extra_fields_blank_row_is_error_not_skipped(self):
        # Five blank fields against a four-column header: the extra
        # field means the export shifted, so this is not a blank line.
        errors = errors_of(HEADER + ",,,,\n")
        self.assertIn("expected 4 fields, found 5", errors[0])

    def test_extra_blank_field_after_real_row_is_error(self):
        errors = errors_of(HEADER + "A,B,5,3,\n")
        self.assertIn("expected 4 fields, found 5", errors[0])

    def test_blank_rows_within_header_width_still_skipped(self):
        bouts = parse_bouts(HEADER + "\nA,B,5,3\n, , ,\n\n")
        self.assertEqual(len(bouts), 1)

    def test_header_must_be_first_row(self):
        errors = errors_of("\n" + HEADER + "A,B,5,3\n")
        self.assertIn("no header row", errors[0])


class ScoreWarningTests(unittest.TestCase):
    """F02: unusual stage scores warn and are kept, never silent."""

    def warnings_for(self, bout):
        return build_report([bout])["warnings"]

    def test_pool_score_above_target_warns_and_is_kept(self):
        report = build_report([Bout("A", "B", 99, 0, stage="pool")])
        self.assertEqual(report["bout_count"], 1)
        self.assertEqual(len(report["warnings"]), 1)
        self.assertIn("pool bout(s) with a score above 5", report["warnings"][0])
        self.assertIn("A 99-0 B", report["warnings"][0])
        self.assertIn("kept as recorded", report["warnings"][0])

    def test_tableau_score_above_target_warns(self):
        warnings = self.warnings_for(Bout("A", "B", 45, 38, stage="tableau"))
        self.assertIn("tableau bout(s) with a score above 15", warnings[0])

    def test_unstaged_high_score_warns_about_team_totals(self):
        warnings = self.warnings_for(Bout("A", "B", 45, 38))
        self.assertIn("no stage recorded", warnings[0])
        self.assertIn("team relay total", warnings[0])

    def test_tied_at_target_and_zero_zero_warn(self):
        self.assertIn("tied at or above",
                      self.warnings_for(Bout("A", "B", 15, 15, stage="tableau"))[0])
        self.assertIn("0-0", self.warnings_for(Bout("A", "B", 0, 0, stage="pool"))[0])

    def test_normal_format_variants_do_not_warn(self):
        bouts = [
            Bout("A", "B", 4, 3, stage="pool"),      # time expiry
            Bout("C", "D", 4, 4, stage="pool"),      # tie below target
            Bout("E", "F", 10, 9, stage="tableau"),  # 10-touch DE variant
            Bout("G", "H", 15, 14, stage="tableau"),
            Bout("I", "J", 5, 4, stage="pool"),
        ]
        self.assertEqual(build_report(bouts)["warnings"], [])

    def test_warnings_aggregate_by_category(self):
        bouts = [Bout("A", "B", 9, 1, stage="pool"),
                 Bout("C", "D", 8, 2, stage="pool")]
        warnings = build_report(bouts)["warnings"]
        self.assertEqual(len(warnings), 1)
        self.assertTrue(warnings[0].startswith("2 pool bout(s)"))

    def test_parsed_unusual_score_warns_in_report(self):
        text = ("fencer_a,fencer_b,score_a,score_b,stage\n"
                "A,B,99,0,pool\n")
        warnings = build_report(parse_bouts(text))["warnings"]
        self.assertIn("above 5", warnings[0])


class FiniteRatingTests(unittest.TestCase):
    """F03: extreme parameters fail cleanly; ratings stay finite."""

    def setUp(self):
        self.bouts = [Bout("A", "B", 5, 3)]

    def test_extreme_initial_and_k_rejected(self):
        for kwargs in (
            {"initial": 1e308}, {"initial": -1e308},
            {"initial": 1_000_001}, {"initial": "1500"},
            {"initial": True}, {"initial": None},
            {"k_factor": 1e308}, {"k_factor": 1_000_001},
            {"k_factor": "32"}, {"k_factor": True},
            {"k_factor": None}, {"k_factor": math.nan},
        ):
            with self.subTest(kwargs=kwargs):
                with self.assertRaises(ValueError):
                    elo_ratings(self.bouts, **kwargs)
                with self.assertRaises(ValueError):
                    build_report(self.bouts, **kwargs)

    def test_enormous_integer_parameters_raise_value_error(self):
        for kwargs in ({"initial": 10**400}, {"k_factor": 10**400}):
            with self.subTest(kwargs=kwargs), self.assertRaisesRegex(ValueError, "supported numeric range"):
                elo_ratings(self.bouts, **kwargs)
        with self.assertRaisesRegex(ValueError, "supported numeric range"):
            expected_score(10**400, 1500)

    def test_boundary_parameters_accepted_and_finite(self):
        ratings = elo_ratings(self.bouts, initial=1_000_000, k_factor=1_000_000)
        self.assertEqual(ratings, {"A": 1_500_000.0, "B": 500_000.0})
        report = build_report(self.bouts, initial=1_000_000, k_factor=1_000_000)
        # Must serialize as valid JSON with no Infinity or NaN.
        json.dumps(report, allow_nan=False)

    def test_expected_score_rejects_non_finite_and_non_numeric(self):
        for args in ((math.inf, 1500), (1500, math.nan), ("1500", 1500),
                     (True, 1500), (None, 1500)):
            with self.subTest(args=args):
                with self.assertRaises(ValueError):
                    expected_score(*args)

    def test_finite_check_raises_clean_error(self):
        for value in (math.inf, -math.inf, math.nan):
            with self.subTest(value=value):
                with self.assertRaisesRegex(ValueError, "non-finite"):
                    _finite_rating(value, "A")
        self.assertEqual(_finite_rating(1500.0, "A"), 1500.0)


class UnicodeNameTests(unittest.TestCase):
    """F04: NFC identity, accents preserved."""

    PRECOMPOSED = "Jos\u00e9"       # Jose with precomposed e-acute
    COMBINING = "Jose\u0301"        # Jose with combining acute accent

    def test_name_key_merges_precomposed_and_combining(self):
        self.assertEqual(name_key(self.PRECOMPOSED), name_key(self.COMBINING))

    def test_spelling_variants_merge_into_one_athlete(self):
        text = (HEADER
                + f"{self.PRECOMPOSED},Sam Carter,5,3\n"
                + f"{self.COMBINING},Sam Carter,5,2\n")
        bouts = parse_bouts(text)
        stats = athlete_statistics(bouts)
        self.assertEqual(set(stats), {self.PRECOMPOSED, "Sam Carter"})
        self.assertEqual(stats[self.PRECOMPOSED]["wins"], 2)
        # Display name is the NFC (precomposed) form either way.
        self.assertEqual(bouts[1].fencer_a, self.PRECOMPOSED)

    def test_accents_are_not_stripped(self):
        self.assertNotEqual(name_key("Jose"), name_key(self.PRECOMPOSED))
        bout = Bout("Jose", self.PRECOMPOSED, 5, 3)  # not a self-bout
        self.assertEqual(bout.winner, "Jose")

    def test_self_bout_across_unicode_forms_rejected(self):
        errors = errors_of(HEADER + f"{self.PRECOMPOSED},{self.COMBINING},5,3\n")
        self.assertIn("cannot fence themselves", errors[0])

    def test_combining_accent_weapon_accepted(self):
        text = ("fencer_a,fencer_b,score_a,score_b,weapon\n"
                "A,B,5,3,e\u0301pe\u0301e\n")
        self.assertEqual(parse_bouts(text)[0].weapon, "epee")


class BoutTypeTests(unittest.TestCase):
    """F06: field types and the None policy for optional fields."""

    def test_none_means_not_recorded_for_optional_fields(self):
        bout = Bout("A", "B", 5, 3, date=None, weapon=None, event=None, stage=None)
        self.assertEqual((bout.weapon, bout.event, bout.stage), ("", "", ""))
        self.assertIsNone(bout.date)

    def test_non_string_optional_fields_rejected_not_stringified(self):
        for kwargs in ({"weapon": 123}, {"weapon": True},
                       {"stage": ["pool"]}, {"stage": 1},
                       {"event": 123}, {"event": ["Open"]}):
            with self.subTest(kwargs=kwargs):
                with self.assertRaises(ValueError):
                    Bout("A", "B", 5, 3, **kwargs)

    def test_required_field_types(self):
        for make in (
            lambda: Bout(None, "B", 5, 3),
            lambda: Bout("A", 123, 5, 3),
            lambda: Bout("A", "B", "5", 3),
            lambda: Bout("A", "B", 5, 3, date="2026-11-07"),
            lambda: clean_name(123),
            lambda: Bout("A", "B", 5, 3).result_for(None),
        ):
            with self.assertRaises(ValueError):
                make()

    def test_event_whitespace_collapsed(self):
        bout = Bout("A", "B", 5, 3, event="  Autumn   Open ")
        self.assertEqual(bout.event, "Autumn Open")

    def test_leading_zero_scores_consistent(self):
        bout = parse_bouts(HEADER + "A,B,005,000\n")[0]
        self.assertEqual((bout.score_a, bout.score_b), (5, 0))
        bout = parse_bouts(HEADER + "A,B," + "0" * 5000 + ",3\n")[0]
        self.assertEqual(bout.score_a, 0)

    def test_control_characters_rejected(self):
        with self.assertRaises(ValueError):
            Bout("A\x00", "B", 5, 3)
        with self.assertRaises(ValueError):
            Bout("A", "B", 5, 3, event="Open\x07")
        errors = errors_of(HEADER + "A\x00,B,5,3\n")
        self.assertIn("control characters", errors[0])
        errors = errors_of("fencer_a\x00,fencer_b,score_a,score_b\nA,B,5,3\n")
        self.assertIn("control characters", errors[0])

    def test_non_ascii_digit_score_rejected(self):
        errors = errors_of(HEADER + "A,B,\u0665,3\n")  # Arabic-Indic five
        self.assertIn("score_a", errors[0])


class RankingTests(unittest.TestCase):
    def test_ranking_uses_unrounded_elo(self):
        # With K=1, Aaron and Eve each gain exactly 0.5 for beating a
        # fresh opponent. Carl beats Dan, who already lost once, so Carl
        # gains slightly less than 0.5. All three display as 1500.5, and
        # Carl has the best indicator, but unrounded Elo ranks Carl last
        # of the three.
        bouts = [Bout("Eve", "Dan", 5, 4), Bout("Aaron", "Ben", 5, 4),
                 Bout("Carl", "Dan", 15, 0)]
        report = build_report(bouts, k_factor=1)
        names = [a["name"] for a in report["athletes"]]
        self.assertEqual(names[:3], ["Aaron", "Eve", "Carl"])
        self.assertEqual([a["elo"] for a in report["athletes"][:3]],
                         [1500.5, 1500.5, 1500.5])
        self.assertGreater(report["athletes"][2]["indicator"],
                           report["athletes"][0]["indicator"])


if __name__ == "__main__":
    unittest.main()
