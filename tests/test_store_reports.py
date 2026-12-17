import json
import tempfile
import unittest
from pathlib import Path

from ad_spend_optimizer.alerts import build_alerts
from ad_spend_optimizer.demo import demo_records
from ad_spend_optimizer.models import CampaignRecord, Config
from ad_spend_optimizer.optimizer import analyse, build_plan
from ad_spend_optimizer.reports import (analysis_dict, platform_breakdown,
                                        render_html, render_json,
                                        render_markdown, render_plan_csv,
                                        render_plan_terminal, render_terminal,
                                        top_bottom)
from ad_spend_optimizer.store import Store, compare_snapshots, resolve_data_dir
import os


class StoreTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Store(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()


class TestStore(StoreTestCase):
    def test_add_and_dedup(self):
        records = demo_records()
        added, dupes = self.store.add_records(records)
        self.assertEqual((added, dupes), (7, 0))
        added, dupes = self.store.add_records(records)  # re-import same file
        self.assertEqual((added, dupes), (0, 7))

    def test_persistence_round_trip(self):
        self.store.add_records(demo_records())
        reloaded = Store(self.tmp.name)
        self.assertEqual(len(reloaded.records), 7)

    def test_backup_created_and_used_on_corruption(self):
        self.store.add_records(demo_records())
        self.store.config.margin = 0.5
        self.store.save()  # second save creates .bak of the first state
        self.assertTrue(self.store.backup_path.exists())
        self.store.path.write_text("{not json", encoding="utf-8")
        recovered = Store(self.tmp.name)
        self.assertEqual(len(recovered.records), 7)

    def test_config_persisted(self):
        self.store.config.margin = 0.35
        self.store.save()
        self.assertEqual(Store(self.tmp.name).config.margin, 0.35)

    def test_reset_keeps_config(self):
        self.store.add_records(demo_records())
        self.store.config.margin = 0.35
        self.store.reset()
        self.assertEqual(self.store.records, [])
        self.assertEqual(self.store.config.margin, 0.35)

    def test_snapshot_and_compare(self):
        self.store.add_records(demo_records())
        first = self.store.take_snapshot("week-1")
        self.assertEqual(first["spend"], 3630)
        self.assertAlmostEqual(first["roas"], 12980 / 3630)
        self.store.add_records([CampaignRecord(
            "meta", "Extra", spend=370, impressions=1000, clicks=10,
            conversions=2, revenue=1020, date="2026-12-11")])
        second = self.store.take_snapshot("week-2")
        deltas = compare_snapshots(first, second)
        self.assertEqual(deltas["spend"]["change"], 370)
        self.assertAlmostEqual(deltas["spend"]["change_pct"], 370 / 3630 * 100)
        self.assertEqual(self.store.find_snapshot("week-1")["id"], 1)
        self.assertEqual(self.store.find_snapshot("2")["label"], "week-2")
        self.assertIsNone(self.store.find_snapshot("nope"))

    def test_resolve_data_dir_env(self):
        old = os.environ.get("AD_SPEND_OPTIMIZER_DATA_DIR")
        os.environ["AD_SPEND_OPTIMIZER_DATA_DIR"] = "/tmp/from-env"
        try:
            self.assertEqual(str(resolve_data_dir()), "/tmp/from-env")
            self.assertEqual(str(resolve_data_dir("/tmp/explicit")), "/tmp/explicit")
        finally:
            if old is None:
                del os.environ["AD_SPEND_OPTIMIZER_DATA_DIR"]
            else:
                os.environ["AD_SPEND_OPTIMIZER_DATA_DIR"] = old


class TestReports(unittest.TestCase):
    def setUp(self):
        self.cfg = Config()
        self.result = analyse(demo_records(), self.cfg)
        self.alerts = build_alerts(self.result["verdicts"], self.result["fatigue"],
                                   self.result["waste"], self.cfg)
        self.args = (self.result["verdicts"], self.result["fatigue"],
                     self.result["waste"], self.alerts, self.cfg)

    def test_terminal_dashboard(self):
        text = render_terminal(*self.args)
        self.assertIn("$3,630.00", text)
        self.assertIn("ROAS 3.58x", text)
        self.assertIn("[SCALE] Prospecting - Broad", text)
        self.assertIn("PLATFORM BREAKDOWN", text)

    def test_markdown_report(self):
        text = render_markdown(*self.args)
        self.assertIn("# Ad Spend Report", text)
        self.assertIn("| Prospecting - Broad | meta | scale |", text)

    def test_json_report(self):
        data = json.loads(render_json(*self.args))
        self.assertEqual(data["totals"]["spend"], 3630)
        self.assertEqual(len(data["campaigns"]), 7)
        self.assertEqual(data["waste"]["zero_conversion_spend"], 300)

    def test_html_self_contained(self):
        text = render_html(*self.args)
        self.assertIn("<style>", text)
        self.assertNotIn("<script", text)
        self.assertNotIn("http://", text)
        self.assertNotIn("https://", text)
        self.assertIn("Spark - Old Creative", text)

    def test_html_escapes_campaign_names(self):
        records = [CampaignRecord("meta", "<b>X</b>", spend=100, revenue=300,
                                  conversions=5, impressions=1000, clicks=10)]
        result = analyse(records, self.cfg)
        text = render_html(result["verdicts"], [], result["waste"], [], self.cfg)
        self.assertIn("&lt;b&gt;", text)
        self.assertNotIn("<b>X</b>", text)

    def test_plan_csv(self):
        plan = build_plan(self.result["verdicts"], self.cfg)
        text = render_plan_csv(plan)
        lines = text.strip().splitlines()
        self.assertEqual(len(lines), 8)  # header + 7 campaigns
        self.assertIn("proposed_spend", lines[0])
        self.assertIn("Spark - Old Creative", text)

    def test_plan_terminal(self):
        plan = build_plan(self.result["verdicts"], self.cfg)
        text = render_plan_terminal(plan, self.cfg)
        self.assertIn("BUDGET REALLOCATION PLAN", text)
        self.assertIn("85%", text)

    def test_platform_breakdown(self):
        rows = platform_breakdown(self.result["summaries"], self.cfg)
        self.assertEqual([r["platform"] for r in rows], ["meta", "google", "tiktok"])
        self.assertEqual(rows[0]["spend"], 1530)

    def test_top_bottom(self):
        top, bottom = top_bottom(self.result["verdicts"])
        self.assertEqual(top[0].summary.campaign, "Retargeting - Cart")
        self.assertEqual(bottom[0].summary.campaign, "Spark - Old Creative")

    def test_analysis_dict_shape(self):
        data = analysis_dict(*self.args)
        for key in ("config", "totals", "platforms", "campaigns",
                    "fatigue", "waste", "alerts"):
            self.assertIn(key, data)


if __name__ == "__main__":
    unittest.main()
