"""Guard rails: sample files, schema, README, and packaging stay in sync."""
import copy
import json
import tomllib
import unittest
from pathlib import Path

from jsonschema import Draft202012Validator, FormatChecker

from fencing_analytics import __version__, build_report, load_bouts, report_to_markdown

ROOT = Path(__file__).resolve().parent.parent


class SampleDataTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.bouts = load_bouts(ROOT / "examples" / "sample_bouts.csv")
        cls.report = build_report(cls.bouts)
        cls.schema = json.loads((ROOT / "examples" / "report.schema.json").read_text())
        Draft202012Validator.check_schema(cls.schema)
        cls.validator = Draft202012Validator(cls.schema, format_checker=FormatChecker())

    def test_sample_is_fictional_and_warning_free(self):
        self.assertEqual(self.report["warnings"], [])
        self.assertTrue(all("fictional" in event for event in self.report["events"]))

    def test_sample_report_json_matches_generated_report(self):
        saved = json.loads((ROOT / "examples" / "sample_report.json").read_text())
        self.assertEqual(saved, self.report)

    def test_report_matches_schema(self):
        self.validator.validate(self.report)

    def test_schema_validator_catches_mutations(self):
        mutations = []

        def mutated(change):
            report = copy.deepcopy(self.report)
            change(report)
            mutations.append(report)

        mutated(lambda r: r["athletes"][0].update(elo="1555.9"))
        mutated(lambda r: r["athletes"][0].update(extra_key=1))
        mutated(lambda r: r["athletes"][0].pop("wins"))
        mutated(lambda r: r["athletes"][0].update(win_rate=1.5))
        mutated(lambda r: r["athletes"][0].update(form="WX"))
        mutated(lambda r: r["athletes"][0].update(bouts=0))
        mutated(lambda r: r["athletes"][0]["rating_history"][0].update(result="X"))
        mutated(lambda r: r["athletes"][0]["stage_records"].update(semifinal={}))
        mutated(lambda r: r.update(weapons=["banana"]))
        mutated(lambda r: r.update(schema_version=2))
        mutated(lambda r: r["model"].update(k_factor=0))
        mutated(lambda r: r["model"].update(k_factor=2_000_000))
        mutated(lambda r: r["model"].update(initial_rating=2_000_000))
        mutated(lambda r: r["date_range"].update(first="11/07/2026"))
        mutated(lambda r: r["head_to_head"][0].update(touches_a=-1))
        mutated(lambda r: r.update(events=["Open", "Open"]))
        for report in mutations:
            with self.subTest(report=str(report)[:60]):
                self.assertFalse(self.validator.is_valid(report))

    def test_readme_ranking_table_matches_generated_markdown(self):
        readme = (ROOT / "README.md").read_text()
        markdown = report_to_markdown(self.report)
        # Ranking and stage-split rows only; the head-to-head table is
        # summarized in the README rather than reproduced in full.
        before_head_to_head = markdown.split("## Head-to-head")[0]
        ranking_rows = [
            line for line in before_head_to_head.splitlines()
            if line.startswith("| ") and "Athlete" not in line
        ]
        self.assertTrue(ranking_rows)
        for row in ranking_rows:
            self.assertIn(row, readme)

    def test_pyproject_version_matches_package(self):
        pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text())
        self.assertEqual(pyproject["project"]["version"], __version__)

    def test_package_metadata_has_no_homepage(self):
        # This repository is separate from College Fencing Central, so
        # package metadata must not claim that site as its homepage. The
        # README Related project section is the only link to it.
        pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text())
        urls = pyproject["project"].get("urls", {})
        self.assertNotIn("Homepage", urls)
        self.assertNotIn(
            "collegefencingcentral.com", (ROOT / "pyproject.toml").read_text()
        )
        self.assertIn(
            "[College Fencing Central](https://collegefencingcentral.com)",
            (ROOT / "README.md").read_text(),
        )

    def test_ci_workflow_exists_for_badge(self):
        workflow = (ROOT / ".github" / "workflows" / "tests.yml").read_text()
        self.assertIn("unittest", workflow)
        self.assertIn("actions/workflows/tests.yml/badge.svg",
                      (ROOT / "README.md").read_text())


if __name__ == "__main__":
    unittest.main()
