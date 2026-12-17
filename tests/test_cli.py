import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

from fencing_analytics import __version__
from fencing_analytics.cli import main

ROOT = Path(__file__).resolve().parent.parent
SAMPLE = ROOT / "examples" / "sample_bouts.csv"


def run_cli(argv, stdin_text=None):
    out, err = io.StringIO(), io.StringIO()
    stdin = io.StringIO(stdin_text) if stdin_text is not None else io.StringIO()
    with mock.patch("sys.stdin", stdin), redirect_stdout(out), redirect_stderr(err):
        code = main(argv)
    return code, out.getvalue(), err.getvalue()


class CliTests(unittest.TestCase):
    def test_markdown_report_from_sample(self):
        code, out, err = run_cli([str(SAMPLE)])
        self.assertEqual(code, 0)
        self.assertEqual(err, "")
        self.assertIn("# Fencing Analytics Report", out)
        self.assertIn("## Head-to-head", out)
        self.assertIn("Maya Patel", out)

    def test_json_report_from_sample(self):
        code, out, _ = run_cli([str(SAMPLE), "--format", "json"])
        report = json.loads(out)
        self.assertEqual(code, 0)
        self.assertEqual(report["bout_count"], 25)
        self.assertEqual(report["athlete_count"], 6)
        self.assertEqual(report["athletes"][0]["name"], "Maya Patel")

    def test_missing_file_exit_1_stderr_only(self):
        code, out, err = run_cli(["does-not-exist.csv"])
        self.assertEqual(code, 1)
        self.assertEqual(out, "")
        self.assertIn("file not found", err)

    def test_directory_input_is_clean_error(self):
        code, out, err = run_cli([str(ROOT)])
        self.assertEqual(code, 1)
        self.assertIn("directory", err)
        self.assertNotIn("Traceback", err)

    def test_invalid_utf8_is_clean_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "bad.csv"
            path.write_bytes(b"\xff\xfe\x00bad")
            code, _, err = run_cli([str(path)])
        self.assertEqual(code, 1)
        self.assertIn("UTF-8", err)

    def test_data_errors_exit_1_and_list_every_row(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "bad.csv"
            path.write_text("fencer_a,fencer_b,score_a,score_b\nA,B,x,3\nA,A,5,3\n")
            code, out, err = run_cli([str(path)])
        self.assertEqual(code, 1)
        self.assertEqual(out, "")
        self.assertIn("row 2", err)
        self.assertIn("row 3", err)

    def test_stdin_input(self):
        code, out, _ = run_cli(
            ["-", "--format", "json"],
            stdin_text="fencer_a,fencer_b,score_a,score_b\nA,B,5,3\n",
        )
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["bout_count"], 1)

    def test_output_file_written_atomically(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "report.json"
            code, out, _ = run_cli(
                [str(SAMPLE), "--format", "json", "--output", str(target)]
            )
            self.assertEqual(code, 0)
            self.assertEqual(out, "")
            self.assertEqual(json.loads(target.read_text())["bout_count"], 25)
            # No temp files left behind.
            self.assertEqual([p.name for p in Path(tmp).iterdir()], ["report.json"])

    def test_output_same_as_input_refused_and_input_intact(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "bouts.csv"
            original = "fencer_a,fencer_b,score_a,score_b\nA,B,5,3\n"
            path.write_text(original)
            code, _, err = run_cli([str(path), "--output", str(path)])
            self.assertEqual(code, 1)
            self.assertIn("same file", err)
            self.assertEqual(path.read_text(), original)

    def test_unwritable_output_is_clean_error(self):
        code, _, err = run_cli(
            [str(SAMPLE), "--output", "/nonexistent-dir-xyz/report.md"]
        )
        self.assertEqual(code, 1)
        self.assertIn("could not write", err)

    def test_warnings_go_to_stderr_not_stdout_json(self):
        code, out, err = run_cli(
            ["-", "--format", "json"],
            stdin_text="fencer_a,fencer_b,score_a,score_b\nA,B,5,3\nA,B,5,3\n",
        )
        self.assertEqual(code, 0)
        self.assertIn("warning:", err)
        self.assertTrue(json.loads(out)["warnings"])

    def test_k_factor_and_initial_rating_options(self):
        code, out, _ = run_cli(
            ["-", "--format", "json", "--k-factor", "10", "--initial-rating", "1000"],
            stdin_text="fencer_a,fencer_b,score_a,score_b\nA,B,5,3\n",
        )
        report = json.loads(out)
        self.assertEqual(code, 0)
        self.assertEqual(report["athletes"][0]["elo"], 1005.0)
        self.assertEqual(report["model"]["k_factor"], 10.0)

    def test_invalid_k_factor_is_usage_error_exit_2(self):
        with redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit) as ctx:
                main([str(SAMPLE), "--k-factor", "0"])
        self.assertEqual(ctx.exception.code, 2)

    def test_help_and_version_exit_0(self):
        for argv in (["--help"], ["--version"]):
            out = io.StringIO()
            with redirect_stdout(out):
                with self.assertRaises(SystemExit) as ctx:
                    main(argv)
            self.assertEqual(ctx.exception.code, 0)
            self.assertTrue(out.getvalue())
        out = io.StringIO()
        with redirect_stdout(out):
            with self.assertRaises(SystemExit):
                main(["--version"])
        self.assertIn(__version__, out.getvalue())

    def test_non_finite_initial_rating_is_usage_error(self):
        with redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit) as ctx:
                main([str(SAMPLE), "--initial-rating", "nan"])
        self.assertEqual(ctx.exception.code, 2)

    def test_extreme_rating_parameters_are_usage_errors(self):
        for argv in (
            [str(SAMPLE), "--k-factor", "1e308"],
            [str(SAMPLE), "--k-factor", "1000001"],
            [str(SAMPLE), "--k-factor", "inf"],
            [str(SAMPLE), "--initial-rating", "1e308"],
            [str(SAMPLE), "--initial-rating", "-1000001"],
        ):
            with self.subTest(argv=argv):
                with redirect_stderr(io.StringIO()):
                    with self.assertRaises(SystemExit) as ctx:
                        main(argv)
                self.assertEqual(ctx.exception.code, 2)

    def test_boundary_rating_parameters_produce_finite_json(self):
        code, out, _ = run_cli(
            ["-", "--format", "json", "--initial-rating", "1000000",
             "--k-factor", "1000000"],
            stdin_text="fencer_a,fencer_b,score_a,score_b\nA,B,5,3\n",
        )
        self.assertEqual(code, 0)
        self.assertNotIn("Infinity", out)
        self.assertNotIn("NaN", out)
        self.assertEqual(json.loads(out)["athletes"][0]["elo"], 1500000.0)

    def test_malformed_csv_is_clean_error_exit_1(self):
        code, out, err = run_cli(
            ["-"], stdin_text='fencer_a,fencer_b,score_a,score_b\n"A,B,5,3\n'
        )
        self.assertEqual(code, 1)
        self.assertEqual(out, "")
        self.assertIn("row 2: malformed CSV", err)
        self.assertNotIn("Traceback", err)

    def test_unusual_score_warns_on_stderr_and_in_json(self):
        code, out, err = run_cli(
            ["-", "--format", "json"],
            stdin_text=("fencer_a,fencer_b,score_a,score_b,stage\n"
                        "A,B,99,0,pool\n"),
        )
        self.assertEqual(code, 0)
        self.assertIn("warning:", err)
        self.assertIn("above 5", err)
        self.assertTrue(json.loads(out)["warnings"])

    def test_rating_error_is_clean_error_exit_1(self):
        with mock.patch(
            "fencing_analytics.cli.build_report",
            side_effect=ValueError("rating for A became non-finite"),
        ):
            code, out, err = run_cli(
                ["-"], stdin_text="fencer_a,fencer_b,score_a,score_b\nA,B,5,3\n"
            )
        self.assertEqual(code, 1)
        self.assertEqual(out, "")
        self.assertIn("non-finite", err)
        self.assertNotIn("Traceback", err)


if __name__ == "__main__":
    unittest.main()
