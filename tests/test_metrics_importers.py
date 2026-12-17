import unittest

from ad_spend_optimizer.importers import (detect_platform, normalise_platform,
                                          parse_csv_text, parse_date,
                                          parse_number)
from ad_spend_optimizer.metrics import (compute_metrics, fmt_money, fmt_pct,
                                        fmt_ratio, median_ctr, safe_div)
from ad_spend_optimizer.models import CampaignRecord, Config, aggregate


class TestMetrics(unittest.TestCase):
    def setUp(self):
        self.cfg = Config()  # margin 40%, target ROAS 3

    def test_break_even_roas(self):
        self.assertAlmostEqual(self.cfg.break_even_roas, 2.5)
        self.assertAlmostEqual(Config(margin=0.5).break_even_roas, 2.0)

    def test_config_validation(self):
        with self.assertRaises(ValueError):
            Config(margin=0).validate()
        with self.assertRaises(ValueError):
            Config(margin=1.5).validate()

    def test_core_metrics(self):
        m = compute_metrics(1000, 100000, 2000, 50, 4000, self.cfg)
        self.assertAlmostEqual(m.ctr, 0.02)
        self.assertAlmostEqual(m.cpc, 0.5)
        self.assertAlmostEqual(m.cpm, 10.0)
        self.assertAlmostEqual(m.cvr, 0.025)
        self.assertAlmostEqual(m.cpa, 20.0)
        self.assertAlmostEqual(m.roas, 4.0)
        self.assertAlmostEqual(m.aov, 80.0)

    def test_profit(self):
        m = compute_metrics(1000, 0, 0, 50, 4000, self.cfg)
        self.assertAlmostEqual(m.profit, 600.0)  # 4000*0.4 - 1000

    def test_break_even_and_target_cpa(self):
        m = compute_metrics(1000, 0, 0, 50, 4000, self.cfg)
        self.assertAlmostEqual(m.break_even_cpa, 32.0)   # 80 * 0.4
        self.assertAlmostEqual(m.target_cpa, 80 / 3)

    def test_zero_denominators_are_none(self):
        m = compute_metrics(100, 0, 0, 0, 0, self.cfg)
        self.assertIsNone(m.ctr)
        self.assertIsNone(m.cpc)
        self.assertIsNone(m.cpa)
        self.assertIsNone(m.aov)
        self.assertEqual(m.roas, 0.0)

    def test_safe_div(self):
        self.assertIsNone(safe_div(1, 0))
        self.assertEqual(safe_div(6, 3), 2.0)

    def test_formatting(self):
        self.assertEqual(fmt_money(1234.5), "$1,234.50")
        self.assertEqual(fmt_money(-50), "-$50.00")
        self.assertEqual(fmt_money(None), "n/a")
        self.assertEqual(fmt_pct(0.025), "2.50%")
        self.assertEqual(fmt_ratio(3.576), "3.58x")

    def test_median_ctr(self):
        records = [CampaignRecord("meta", f"C{i}", impressions=100, clicks=c)
                   for i, c in enumerate([1, 2, 6])]
        self.assertAlmostEqual(median_ctr(aggregate(records)), 0.02)


class TestAggregate(unittest.TestCase):
    def test_groups_and_sums(self):
        records = [
            CampaignRecord("meta", "A", spend=100, impressions=1000, clicks=20,
                           conversions=2, revenue=200, date="2026-12-01", reach=500),
            CampaignRecord("meta", "A", spend=150, impressions=1500, clicks=30,
                           conversions=3, revenue=300, date="2026-12-02", reach=600),
            CampaignRecord("google", "A", spend=50),
        ]
        summaries = aggregate(records)
        self.assertEqual(len(summaries), 2)
        top = summaries[0]
        self.assertEqual(top.spend, 250)
        self.assertEqual(top.row_count, 2)
        self.assertEqual(top.dates, ["2026-12-01", "2026-12-02"])

    def test_frequency_derived_from_reach(self):
        records = [CampaignRecord("meta", "A", impressions=1000, reach=400)]
        self.assertAlmostEqual(aggregate(records)[0].frequency, 2.5)

    def test_dedup_key_stable(self):
        a = CampaignRecord("meta", "A", spend=100, date="2026-12-01")
        b = CampaignRecord("meta", "a", spend=100.0, date="2026-12-01")
        self.assertEqual(a.dedup_key(), b.dedup_key())


class TestParseNumber(unittest.TestCase):
    def test_currency_and_commas(self):
        self.assertEqual(parse_number("$1,234.56"), 1234.56)

    def test_percent(self):
        self.assertEqual(parse_number("2.5%"), 2.5)

    def test_blanks_and_dashes(self):
        for raw in ("", "--", "-", None, "n/a"):
            self.assertIsNone(parse_number(raw))

    def test_accounting_negative(self):
        self.assertEqual(parse_number("(50.00)"), -50.0)

    def test_k_suffix(self):
        self.assertEqual(parse_number("1.2k"), 1200.0)

    def test_garbage(self):
        self.assertIsNone(parse_number("abc"))


class TestParseDate(unittest.TestCase):
    def test_iso(self):
        self.assertEqual(parse_date("2026-12-10"), "2026-12-10")

    def test_slashes(self):
        self.assertEqual(parse_date("10/12/2026"), "2026-12-10")

    def test_range_keeps_start(self):
        self.assertEqual(parse_date("2026-12-01 - 2026-12-07"), "2026-12-01")

    def test_invalid(self):
        self.assertIsNone(parse_date("not a date"))


META_CSV = """Campaign name,Reporting starts,Amount spent (USD),Impressions,Reach,Frequency,Link clicks,Results,Purchases conversion value
Prospecting,2026-12-10,"$1,000.00",100000,40000,2.5,2000,50,"$4,000.00"
"""

GOOGLE_CSV = """Campaign,Day,Cost,Impr.,Clicks,Conversions,Conv. value
Search - Brand,2026-12-10,800,40000,2400,60,3600
"""

TIKTOK_CSV = """Campaign name,Date,Cost,Impressions,Clicks,Conversions,Total conversion value
Spark,2026-12-10,400,80000,1600,20,1400
"""

GENERIC_CSV = """platform,campaign,date,spend,impressions,clicks,conversions,revenue
meta,Generic One,2026-12-10,100,10000,200,5,300
"""


class TestImporters(unittest.TestCase):
    def test_meta_detect_and_parse(self):
        result = parse_csv_text(META_CSV)
        self.assertEqual(result.platform, "meta")
        rec = result.records[0]
        self.assertEqual(rec.spend, 1000)
        self.assertEqual(rec.clicks, 2000)
        self.assertEqual(rec.revenue, 4000)
        self.assertEqual(rec.frequency, 2.5)

    def test_google_detect_and_parse(self):
        result = parse_csv_text(GOOGLE_CSV)
        self.assertEqual(result.platform, "google")
        self.assertEqual(result.records[0].impressions, 40000)
        self.assertEqual(result.records[0].revenue, 3600)

    def test_tiktok_detect_and_parse(self):
        result = parse_csv_text(TIKTOK_CSV)
        self.assertEqual(result.platform, "tiktok")
        self.assertEqual(result.records[0].revenue, 1400)

    def test_generic_with_platform_column(self):
        result = parse_csv_text(GENERIC_CSV)
        self.assertEqual(result.records[0].platform, "meta")

    def test_platform_override(self):
        result = parse_csv_text(GENERIC_CSV.replace("meta,", "facebook,"),
                                platform="google")
        self.assertEqual(result.platform, "google")

    def test_filename_hint(self):
        self.assertEqual(detect_platform(["Campaign", "Cost"], "tiktok-export.csv"),
                         "tiktok")

    def test_revenue_derived_from_roas(self):
        csv_text = "Campaign,Cost,Impressions,Clicks,Conversions,ROAS\nA,200,1000,50,5,3.5\n"
        result = parse_csv_text(csv_text)
        self.assertEqual(result.records[0].revenue, 700)

    def test_link_clicks_preferred(self):
        csv_text = ("Campaign name,Amount spent,Impressions,Clicks (all),Link clicks,"
                    "Results,Purchases conversion value\nA,100,1000,90,40,2,200\n")
        result = parse_csv_text(csv_text)
        self.assertEqual(result.records[0].clicks, 40)

    def test_total_row_skipped(self):
        csv_text = "Campaign,Cost,Impressions,Clicks,Conversions,Conv. value\nTotal,100,1000,10,1,50\nA,50,500,5,1,80\n"
        result = parse_csv_text(csv_text)
        self.assertEqual(len(result.records), 1)
        self.assertEqual(result.rows_skipped, 1)

    def test_bad_rows_collected_not_fatal(self):
        csv_text = ("Campaign,Cost,Impressions,Clicks,Conversions,Conv. value\n"
                    "Bad,,1000,10,1,50\nNeg,-5,1000,10,1,50\nGood,50,500,5,1,80\n")
        result = parse_csv_text(csv_text)
        self.assertEqual(len(result.records), 1)
        self.assertEqual(len(result.errors), 2)

    def test_missing_campaign_column(self):
        result = parse_csv_text("Foo,Bar\n1,2\n")
        self.assertEqual(result.records, [])
        self.assertTrue(result.errors)

    def test_empty_file(self):
        self.assertTrue(parse_csv_text("").errors)

    def test_normalise_platform_aliases(self):
        self.assertEqual(normalise_platform("Facebook"), "meta")
        self.assertEqual(normalise_platform("Google Ads"), "google")
        self.assertEqual(normalise_platform(None), "generic")


if __name__ == "__main__":
    unittest.main()
