import unittest

from ad_spend_optimizer.alerts import build_alerts
from ad_spend_optimizer.demo import demo_records
from ad_spend_optimizer.models import CampaignRecord, CampaignSummary, Config
from ad_spend_optimizer.optimizer import (CUT, INSUFFICIENT, KEEP, SCALE, WATCH,
                                          analyse, build_plan, classify,
                                          detect_fatigue, wasted_spend)


def summary(spend, revenue, conversions=10, impressions=10000, clicks=200,
            platform="meta", campaign="C", frequency=None, reach=None):
    return CampaignSummary(platform=platform, campaign=campaign, spend=spend,
                           revenue=revenue, conversions=conversions,
                           impressions=impressions, clicks=clicks,
                           frequency=frequency, reach=reach)


class TestClassify(unittest.TestCase):
    def setUp(self):
        self.cfg = Config()  # break-even 2.5x, target 3x

    def test_scale(self):
        v = classify(summary(1000, 4000, conversions=50), self.cfg)
        self.assertEqual(v.classification, SCALE)

    def test_keep_below_target(self):
        v = classify(summary(1000, 2700), self.cfg)  # ROAS 2.7
        self.assertEqual(v.classification, KEEP)

    def test_keep_when_too_few_conversions_to_scale(self):
        v = classify(summary(100, 400, conversions=2), self.cfg)
        self.assertEqual(v.classification, KEEP)
        self.assertIn("conversions", v.reasons[0])

    def test_watch_just_below_break_even(self):
        v = classify(summary(1000, 2200), self.cfg)  # ROAS 2.2, >= 0.8*2.5
        self.assertEqual(v.classification, WATCH)

    def test_cut_well_below_break_even(self):
        v = classify(summary(600, 900), self.cfg)  # ROAS 1.5
        self.assertEqual(v.classification, CUT)

    def test_cut_zero_conversions(self):
        v = classify(summary(300, 0, conversions=0), self.cfg)
        self.assertEqual(v.classification, CUT)

    def test_insufficient_data(self):
        v = classify(summary(30, 80, conversions=1), self.cfg)
        self.assertEqual(v.classification, INSUFFICIENT)

    def test_margin_changes_verdict(self):
        # At 60% margin break-even is 1.67x, so ROAS 2.2 becomes profitable.
        v = classify(summary(1000, 2200), Config(margin=0.6))
        self.assertEqual(v.classification, KEEP)


class TestPlan(unittest.TestCase):
    def setUp(self):
        self.cfg = Config()
        self.result = analyse(demo_records(), self.cfg)
        self.plan = build_plan(self.result["verdicts"], self.cfg)

    def row(self, name):
        return next(r for r in self.plan.rows if r.verdict.summary.campaign == name)

    def test_plan_sums_to_budget(self):
        self.assertAlmostEqual(sum(r.proposed for r in self.plan.rows), 3630, places=2)
        self.assertAlmostEqual(self.plan.unallocated, 0, places=2)

    def test_zero_conversion_cut_to_zero(self):
        self.assertEqual(self.row("Spark - Old Creative").proposed, 0)

    def test_bad_but_not_hopeless_halved_before_normalising(self):
        row = self.row("Search - Generic")
        self.assertLess(row.proposed, 300)  # desired 300, scaled to fit budget
        self.assertGreater(row.proposed, 0)

    def test_winners_grow_but_within_cap(self):
        for name in ("Prospecting - Broad", "Retargeting - Cart"):
            row = self.row(name)
            self.assertGreater(row.proposed, row.current)
            self.assertLessEqual(row.proposed, row.current * 1.30 + 0.01)

    def test_expected_profit_improves(self):
        self.assertGreater(self.plan.expected_profit, self.plan.current_profit)
        self.assertAlmostEqual(self.plan.current_profit, 1562)

    def test_diminishing_return_haircut(self):
        # Prospecting: current rev 4000; extra spend earns 85% of ROAS 4.
        row = self.row("Prospecting - Broad")
        expected = 4000 + (row.proposed - 1000) * 4 * 0.85
        self.assertAlmostEqual(row.expected_revenue, expected, places=2)

    def test_smaller_budget_scales_down(self):
        plan = build_plan(self.result["verdicts"], self.cfg, total_budget=1000)
        self.assertAlmostEqual(sum(r.proposed for r in plan.rows), 1000, places=2)

    def test_min_test_budget_protected(self):
        plan = build_plan(self.result["verdicts"], self.cfg, total_budget=500)
        row = next(r for r in plan.rows
                   if r.verdict.summary.campaign == "Test - New Angle")
        self.assertGreaterEqual(row.proposed, self.cfg.min_test_budget - 0.01)

    def test_huge_budget_reports_unallocated(self):
        plan = build_plan(self.result["verdicts"], self.cfg, total_budget=100000)
        self.assertGreater(plan.unallocated, 0)
        for row in plan.rows:
            if row.verdict.classification == SCALE:
                self.assertLessEqual(row.proposed, row.current * 1.30 + 0.01)

    def test_negative_budget_rejected(self):
        with self.assertRaises(ValueError):
            build_plan(self.result["verdicts"], self.cfg, total_budget=-1)


class TestFatigueAndWaste(unittest.TestCase):
    def setUp(self):
        self.cfg = Config()
        self.result = analyse(demo_records(), self.cfg)

    def test_fatigue_flags_old_creative_only(self):
        names = [f.summary.campaign for f in self.result["fatigue"]]
        self.assertEqual(names, ["Spark - Old Creative"])

    def test_high_frequency_good_ctr_not_flagged(self):
        # Retargeting has frequency 4 but CTR 5%, above the 2% median.
        names = [f.summary.campaign for f in self.result["fatigue"]]
        self.assertNotIn("Retargeting - Cart", names)

    def test_declining_ctr_trend_flagged(self):
        records = []
        for i, clicks in enumerate([100, 100, 40, 40]):
            records.append(CampaignRecord(
                "meta", "Tiring", spend=100, impressions=10000, clicks=clicks,
                conversions=5, revenue=300, date=f"2026-12-0{i + 1}",
                reach=5000, frequency=2.0))
        result = analyse(records, self.cfg)
        self.assertEqual(len(result["fatigue"]), 1)
        self.assertIn("fell", result["fatigue"][0].reasons[0])

    def test_wasted_spend(self):
        waste = self.result["waste"]
        self.assertEqual(waste.below_break_even_spend, 900)   # 600 + 300
        self.assertEqual(waste.zero_conversion_spend, 300)
        self.assertAlmostEqual(waste.wasted_share, 900 / 3630)


class TestAlerts(unittest.TestCase):
    def setUp(self):
        self.cfg = Config()
        result = analyse(demo_records(), self.cfg)
        self.alerts = build_alerts(result["verdicts"], result["fatigue"],
                                   result["waste"], self.cfg)

    def test_critical_first(self):
        self.assertEqual(self.alerts[0].severity, "critical")

    def test_zero_conversion_alert(self):
        self.assertTrue(any("Zero conversions" in a.title for a in self.alerts))

    def test_scale_opportunity_alert(self):
        self.assertTrue(any("Scale opportunity" in a.title for a in self.alerts))

    def test_fatigue_alert(self):
        self.assertTrue(any("fatigue" in a.title.lower() for a in self.alerts))

    def test_wasted_spend_alert(self):
        self.assertTrue(any("wasted" in a.title.lower() for a in self.alerts))

    def test_severity_ordering(self):
        order = {"critical": 0, "warning": 1, "info": 2}
        severities = [order[a.severity] for a in self.alerts]
        self.assertEqual(severities, sorted(severities))


if __name__ == "__main__":
    unittest.main()
