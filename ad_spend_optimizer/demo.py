"""Built-in demo dataset: a small store running Meta, Google and TikTok ads.

Numbers are deliberately round so anyone can verify the maths by hand
(margin 40% -> break-even ROAS 2.50x, target ROAS 3.00x):

  Prospecting - Broad   $1,000 spend, $4,000 revenue -> ROAS 4.00, scale
  Retargeting - Cart      $500 spend, $3,000 revenue -> ROAS 6.00, scale
  Search - Brand          $800 spend, $3,600 revenue -> ROAS 4.50, scale
  Search - Generic        $600 spend,   $900 revenue -> ROAS 1.50, cut
  Spark - UGC             $400 spend, $1,400 revenue -> ROAS 3.50, scale
  Spark - Old Creative    $300 spend,       $0, 0 conversions, cut + fatigue
  Test - New Angle         $30 spend -> insufficient-data
  Totals: $3,630 spend, $12,980 revenue, ROAS 3.58x, profit $1,562.
"""

from __future__ import annotations

from .models import CampaignRecord


def demo_records() -> list[CampaignRecord]:
    return [
        CampaignRecord("meta", "Prospecting - Broad", spend=1000, impressions=100000,
                       clicks=2000, conversions=50, revenue=4000,
                       date="2026-12-10", reach=40000, frequency=2.5, daily_budget=100),
        CampaignRecord("meta", "Retargeting - Cart", spend=500, impressions=20000,
                       clicks=1000, conversions=40, revenue=3000,
                       date="2026-12-10", reach=5000, frequency=4.0, daily_budget=50),
        CampaignRecord("google", "Search - Brand", spend=800, impressions=40000,
                       clicks=2400, conversions=60, revenue=3600,
                       date="2026-12-10", daily_budget=80),
        CampaignRecord("google", "Search - Generic", spend=600, impressions=50000,
                       clicks=1000, conversions=10, revenue=900,
                       date="2026-12-10", daily_budget=60),
        CampaignRecord("tiktok", "Spark - UGC", spend=400, impressions=80000,
                       clicks=1600, conversions=20, revenue=1400,
                       date="2026-12-10", reach=25000, frequency=3.2, daily_budget=40),
        CampaignRecord("tiktok", "Spark - Old Creative", spend=300, impressions=60000,
                       clicks=600, conversions=0, revenue=0,
                       date="2026-12-10", reach=15000, frequency=4.0, daily_budget=30),
        CampaignRecord("meta", "Test - New Angle", spend=30, impressions=5000,
                       clicks=100, conversions=1, revenue=80,
                       date="2026-12-10", reach=4500, frequency=1.1, daily_budget=10),
    ]
