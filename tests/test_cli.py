import io
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from ad_spend_optimizer.cli import main

EXAMPLES = Path(__file__).resolve().parent.parent / "examples"


class CliTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = self.tmp.name

    def tearDown(self):
        self.tmp.cleanup()

    def run_cli(self, *argv):
        buffer = io.StringIO()
        with redirect_stdout(buffer):
            code = main(["--data-dir", self.dir, *argv])
        return code, buffer.getvalue()


class TestCli(CliTestCase):
    def test_demo(self):
        code, out = self.run_cli("demo")
        self.assertEqual(code, 0)
        self.assertIn("AD SPEND DASHBOARD", out)
        self.assertIn("BUDGET REALLOCATION PLAN", out)

    def test_demo_does_not_save_by_default(self):
        self.run_cli("demo")
        _, out = self.run_cli("list")
        self.assertIn("No campaign data", out)

    def test_demo_save(self):
        self.run_cli("demo", "--save")
        _, out = self.run_cli("list")
        self.assertIn("7 record(s)", out)

    def test_import_examples_and_dedup(self):
        files = [str(EXAMPLES / name) for name in
                 ("meta-ads.csv", "google-ads.csv", "tiktok-ads.csv")]
        code, out = self.run_cli("import", *files)
        self.assertEqual(code, 0)
        self.assertIn("platform=meta", out)
        self.assertIn("platform=google", out)
        self.assertIn("platform=tiktok", out)
        _, out = self.run_cli("import", files[0])  # re-import: all duplicates
        self.assertIn("duplicates skipped=3", out)

    def test_import_missing_file(self):
        code, out = self.run_cli("import", "/nope/missing.csv")
        self.assertEqual(code, 1)
        self.assertIn("not found", out)

    def test_add_manual_campaign(self):
        code, out = self.run_cli(
            "add", "--platform", "meta", "--campaign", "Manual",
            "--spend", "200", "--impressions", "10000", "--clicks", "300",
            "--conversions", "10", "--revenue", "800")
        self.assertEqual(code, 0)
        self.assertIn("Added", out)
        _, out = self.run_cli("analyze")
        self.assertIn("Manual", out)

    def test_analyze_plan_alerts_flow(self):
        self.run_cli("demo", "--save")
        for command in ("analyze", "dashboard", "plan", "alerts"):
            code, out = self.run_cli(command)
            self.assertEqual(code, 0, command)
            self.assertTrue(out.strip(), command)

    def test_plan_with_budget_and_csv(self):
        self.run_cli("demo", "--save")
        _, out = self.run_cli("plan", "--budget", "5000")
        self.assertIn("$5,000.00", out)
        _, out = self.run_cli("plan", "--csv")
        self.assertIn("proposed_spend", out)

    def test_export_formats_to_files(self):
        self.run_cli("demo", "--save")
        for fmt, ext in (("markdown", "md"), ("json", "json"),
                         ("html", "html"), ("csv", "csv")):
            target = str(Path(self.dir) / f"report.{ext}")
            code, _ = self.run_cli("export", "--format", fmt, "--output", target)
            self.assertEqual(code, 0, fmt)
            self.assertTrue(Path(target).read_text(encoding="utf-8").strip())

    def test_snapshot_history_compare(self):
        self.run_cli("demo", "--save")
        self.run_cli("snapshot", "--label", "week-1")
        self.run_cli("add", "--platform", "meta", "--campaign", "Extra",
                     "--spend", "370", "--revenue", "1020", "--conversions", "2")
        self.run_cli("snapshot", "--label", "week-2")
        _, out = self.run_cli("history")
        self.assertIn("week-1", out)
        code, out = self.run_cli("compare", "week-1", "week-2")
        self.assertEqual(code, 0)
        self.assertIn("Spend:", out)
        code, _ = self.run_cli("compare", "week-1", "missing")
        self.assertEqual(code, 1)

    def test_config_percent_and_fraction(self):
        _, out = self.run_cli("config", "--margin", "35")
        self.assertIn("margin=35%", out)
        _, out = self.run_cli("config", "--margin", "0.5", "--target-roas", "4")
        self.assertIn("margin=50%", out)
        self.assertIn("break-even ROAS 2.00x", out)

    def test_config_invalid(self):
        code, out = self.run_cli("config", "--margin", "150")
        self.assertEqual(code, 1)
        self.assertIn("Invalid config", out)

    def test_reset_requires_yes(self):
        self.run_cli("demo", "--save")
        code, _ = self.run_cli("reset")
        self.assertEqual(code, 1)
        code, _ = self.run_cli("reset", "--yes")
        self.assertEqual(code, 0)
        _, out = self.run_cli("list")
        self.assertIn("No campaign data", out)

    def test_data_dir_after_subcommand(self):
        buffer = io.StringIO()
        with redirect_stdout(buffer):
            code = main(["demo", "--data-dir", self.dir])
        self.assertEqual(code, 0)

    def test_no_command_shows_help(self):
        code, out = self.run_cli()
        self.assertEqual(code, 0)
        self.assertIn("usage", out.lower())


if __name__ == "__main__":
    unittest.main()
