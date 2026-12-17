"""Derived advertising metrics: CTR, CPC, CPM, CVR, CPA, ROAS, AOV, profit.

Every ratio returns ``None`` when its denominator is zero instead of raising
or inventing a number, so reports can show "n/a" honestly.
"""

from __future__ import annotations

import statistics
from dataclasses import dataclass
from typing import Iterable, Optional

from .models import CampaignSummary, Config


def safe_div(numerator: float, denominator: float) -> Optional[float]:
    return numerator / denominator if denominator else None


@dataclass
class Metrics:
    spend: float
    impressions: int
    clicks: int
    conversions: float
    revenue: float
    ctr: Optional[float] = None        # clicks / impressions (fraction)
    cpc: Optional[float] = None        # spend / clicks
    cpm: Optional[float] = None        # spend per 1,000 impressions
    cvr: Optional[float] = None        # conversions / clicks (fraction)
    cpa: Optional[float] = None        # spend / conversions
    roas: Optional[float] = None       # revenue / spend
    aov: Optional[float] = None        # revenue / conversions
    profit: float = 0.0                # revenue * margin - spend
    break_even_roas: float = 0.0
    break_even_cpa: Optional[float] = None   # aov * margin
    target_cpa: Optional[float] = None       # aov / target_roas


def compute_metrics(spend: float, impressions: int, clicks: int,
                    conversions: float, revenue: float,
                    config: Config) -> Metrics:
    aov = safe_div(revenue, conversions)
    return Metrics(
        spend=spend,
        impressions=impressions,
        clicks=clicks,
        conversions=conversions,
        revenue=revenue,
        ctr=safe_div(clicks, impressions),
        cpc=safe_div(spend, clicks),
        cpm=safe_div(spend * 1000.0, impressions),
        cvr=safe_div(conversions, clicks),
        cpa=safe_div(spend, conversions),
        roas=safe_div(revenue, spend),
        aov=aov,
        profit=revenue * config.margin - spend,
        break_even_roas=config.break_even_roas,
        break_even_cpa=(aov * config.margin) if aov is not None else None,
        target_cpa=(aov / config.target_roas) if aov is not None else None,
    )


def summary_metrics(summary: CampaignSummary, config: Config) -> Metrics:
    return compute_metrics(summary.spend, summary.impressions, summary.clicks,
                           summary.conversions, summary.revenue, config)


def totals_metrics(summaries: Iterable[CampaignSummary], config: Config) -> Metrics:
    rows = list(summaries)
    return compute_metrics(
        spend=sum(r.spend for r in rows),
        impressions=sum(r.impressions for r in rows),
        clicks=sum(r.clicks for r in rows),
        conversions=sum(r.conversions for r in rows),
        revenue=sum(r.revenue for r in rows),
        config=config,
    )


def median_ctr(summaries: Iterable[CampaignSummary]) -> Optional[float]:
    ctrs = [s.clicks / s.impressions for s in summaries if s.impressions > 0]
    return statistics.median(ctrs) if ctrs else None


# --- formatting helpers (shared by every report) ---------------------------

def fmt_money(value: Optional[float], currency: str = "$") -> str:
    if value is None:
        return "n/a"
    sign = "-" if value < 0 else ""
    return f"{sign}{currency}{abs(value):,.2f}"


def fmt_pct(value: Optional[float]) -> str:
    return "n/a" if value is None else f"{value * 100:.2f}%"


def fmt_ratio(value: Optional[float]) -> str:
    return "n/a" if value is None else f"{value:.2f}x"


def fmt_num(value: Optional[float], decimals: int = 0) -> str:
    if value is None:
        return "n/a"
    return f"{value:,.{decimals}f}"
