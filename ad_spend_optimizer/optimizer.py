"""Decision logic: classification, budget reallocation, fatigue, waste.

Classification (per aggregated campaign), with break-even ROAS = 1/margin:
  insufficient-data  spend below the decision threshold
  cut                zero conversions on real spend, or ROAS < 0.8 x break-even
  watch              ROAS between 0.8 x break-even and break-even (nearly there)
  keep               ROAS at/above break-even but below target (or too few
                     conversions to trust scaling yet)
  scale              ROAS at/above target with enough conversion volume
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

from .metrics import Metrics, median_ctr, summary_metrics
from .models import CampaignRecord, CampaignSummary, Config, aggregate

SCALE, KEEP, WATCH, CUT, INSUFFICIENT = "scale", "keep", "watch", "cut", "insufficient-data"
MAX_SCALE_UPLIFT = 0.30      # never propose more than +30% for a winner
KEEP_UPLIFT_CAP = 0.10       # keepers may absorb a little spare budget
WATCH_CUT = 0.25             # watch campaigns lose 25%
DIMINISHING_HAIRCUT = 0.85   # extra spend is assumed 85% as efficient


@dataclass
class Verdict:
    summary: CampaignSummary
    metrics: Metrics
    classification: str
    reasons: list[str] = field(default_factory=list)


def classify(summary: CampaignSummary, config: Config) -> Verdict:
    m = summary_metrics(summary, config)
    be = config.break_even_roas
    reasons: list[str] = []
    if summary.spend < config.min_spend_for_decision:
        reasons.append(
            f"spend ${summary.spend:,.2f} is below the "
            f"${config.min_spend_for_decision:,.0f} decision threshold")
        return Verdict(summary, m, INSUFFICIENT, reasons)
    if summary.conversions <= 0:
        reasons.append(f"${summary.spend:,.2f} spent with zero conversions")
        return Verdict(summary, m, CUT, reasons)
    roas = m.roas or 0.0
    if roas < 0.8 * be:
        reasons.append(f"ROAS {roas:.2f}x is well below break-even {be:.2f}x")
        return Verdict(summary, m, CUT, reasons)
    if roas < be:
        reasons.append(f"ROAS {roas:.2f}x is just below break-even {be:.2f}x")
        return Verdict(summary, m, WATCH, reasons)
    if roas >= config.target_roas and summary.conversions >= config.min_conversions_for_scale:
        reasons.append(
            f"ROAS {roas:.2f}x beats target {config.target_roas:.2f}x with "
            f"{summary.conversions:g} conversions")
        return Verdict(summary, m, SCALE, reasons)
    if roas >= config.target_roas:
        reasons.append(
            f"ROAS {roas:.2f}x beats target but only {summary.conversions:g} "
            f"conversions (< {config.min_conversions_for_scale:g} needed to scale)")
    else:
        reasons.append(f"ROAS {roas:.2f}x is profitable but below target {config.target_roas:.2f}x")
    return Verdict(summary, m, KEEP, reasons)


def classify_all(summaries: list[CampaignSummary], config: Config) -> list[Verdict]:
    return [classify(s, config) for s in summaries]


# --- budget reallocation plan ----------------------------------------------

@dataclass
class PlanRow:
    verdict: Verdict
    current: float
    proposed: float
    expected_revenue: float
    expected_profit: float

    @property
    def change(self) -> float:
        return self.proposed - self.current

    @property
    def change_pct(self) -> Optional[float]:
        return (self.change / self.current) if self.current else None


@dataclass
class Plan:
    rows: list[PlanRow]
    total_budget: float
    current_total: float
    unallocated: float
    expected_revenue: float
    expected_profit: float
    current_revenue: float
    current_profit: float


def _desired_and_cap(verdict: Verdict, config: Config) -> tuple[float, float]:
    """What we would like to spend, and the hard cap, per classification."""
    current = verdict.summary.spend
    cls = verdict.classification
    if cls == SCALE:
        return current * (1 + MAX_SCALE_UPLIFT), current * (1 + MAX_SCALE_UPLIFT)
    if cls == KEEP:
        return current, current * (1 + KEEP_UPLIFT_CAP)
    if cls == WATCH:
        return current * (1 - WATCH_CUT), current * (1 - WATCH_CUT)
    if cls == CUT:
        roas = verdict.metrics.roas or 0.0
        # Hopeless (zero conversions or under half of break-even): switch off.
        # Merely bad: halve it, in case a creative/landing fix rescues it.
        if verdict.summary.conversions <= 0 or roas < 0.5 * config.break_even_roas:
            return 0.0, 0.0
        return current * 0.5, current * 0.5
    # insufficient-data: protect a small test budget so it can prove itself
    desired = max(current, config.min_test_budget)
    return desired, max(desired, config.min_test_budget * 2)


def _expected_revenue(verdict: Verdict, proposed: float) -> float:
    current = verdict.summary.spend
    roas = verdict.metrics.roas
    if roas is None or current <= 0:
        return 0.0
    if proposed <= current:
        return proposed * roas
    # Spend up to today's level earns today's ROAS; the extra slice is
    # haircut because audiences saturate (diminishing returns).
    return current * roas + (proposed - current) * roas * DIMINISHING_HAIRCUT


def build_plan(verdicts: list[Verdict], config: Config,
               total_budget: Optional[float] = None) -> Plan:
    current_total = sum(v.summary.spend for v in verdicts)
    total = current_total if total_budget is None else total_budget
    if total < 0:
        raise ValueError("total budget cannot be negative")
    desired_caps = [_desired_and_cap(v, config) for v in verdicts]
    proposed = [d for d, _ in desired_caps]
    desired_total = sum(proposed)

    if desired_total > total and desired_total > 0:
        # Shrink proportionally, then restore the minimum test budget for
        # insufficient-data campaigns by taking from the largest allocation.
        factor = total / desired_total
        proposed = [p * factor for p in proposed]
        for i, verdict in enumerate(verdicts):
            if verdict.classification == INSUFFICIENT and proposed[i] < config.min_test_budget:
                shortfall = min(config.min_test_budget - proposed[i], total)
                donor = max(range(len(proposed)), key=lambda j: proposed[j])
                take = min(shortfall, proposed[donor])
                if donor != i and take > 0:
                    proposed[donor] -= take
                    proposed[i] += take
    elif desired_total < total:
        # Spare budget flows to keepers (up to their cap), then test budgets.
        spare = total - desired_total
        for cls_order in (KEEP, INSUFFICIENT, SCALE):
            for i, verdict in enumerate(verdicts):
                if spare <= 0:
                    break
                if verdict.classification != cls_order:
                    continue
                room = desired_caps[i][1] - proposed[i]
                add = min(room, spare)
                if add > 0:
                    proposed[i] += add
                    spare -= add
    unallocated = max(0.0, total - sum(proposed))

    rows = []
    for verdict, amount in zip(verdicts, proposed):
        revenue = _expected_revenue(verdict, amount)
        rows.append(PlanRow(
            verdict=verdict, current=verdict.summary.spend, proposed=amount,
            expected_revenue=revenue,
            expected_profit=revenue * config.margin - amount))
    return Plan(
        rows=rows, total_budget=total, current_total=current_total,
        unallocated=unallocated,
        expected_revenue=sum(r.expected_revenue for r in rows),
        expected_profit=sum(r.expected_profit for r in rows),
        current_revenue=sum(v.summary.revenue for v in verdicts),
        current_profit=sum(v.metrics.profit for v in verdicts),
    )


# --- ad fatigue & wasted spend ----------------------------------------------

@dataclass
class FatigueFlag:
    summary: CampaignSummary
    reasons: list[str]


def detect_fatigue(summaries: list[CampaignSummary],
                   records: Optional[list[CampaignRecord]] = None) -> list[FatigueFlag]:
    """Frequency >= 3 with weak/declining CTR suggests a tired audience."""
    med = median_ctr(summaries)
    flags: list[FatigueFlag] = []
    # Pre-compute CTR trend per campaign from dated rows, if available.
    trends: dict[tuple[str, str], float] = {}
    if records:
        by_campaign: dict[tuple[str, str], list[CampaignRecord]] = {}
        for rec in records:
            if rec.date and rec.impressions > 0:
                by_campaign.setdefault((rec.platform, rec.campaign), []).append(rec)
        for key, rows in by_campaign.items():
            if len(rows) < 4:
                continue
            rows.sort(key=lambda r: r.date or "")
            half = len(rows) // 2
            early, late = rows[:half], rows[half:]
            early_ctr = sum(r.clicks for r in early) / max(1, sum(r.impressions for r in early))
            late_ctr = sum(r.clicks for r in late) / max(1, sum(r.impressions for r in late))
            if early_ctr > 0:
                trends[key] = late_ctr / early_ctr
    for summary in summaries:
        reasons: list[str] = []
        ctr = (summary.clicks / summary.impressions) if summary.impressions else None
        freq = summary.frequency
        if freq is not None and freq >= 3 and ctr is not None and med is not None and ctr < med:
            reasons.append(
                f"frequency {freq:.1f} (>= 3) with CTR {ctr * 100:.2f}% below "
                f"account median {med * 100:.2f}%")
        trend = trends.get((summary.platform, summary.campaign))
        if trend is not None and trend < 0.8 and (freq is None or freq >= 2):
            reasons.append(f"CTR fell {(1 - trend) * 100:.0f}% between the first and second half of the period")
        if reasons:
            flags.append(FatigueFlag(summary=summary, reasons=reasons))
    return flags


@dataclass
class WasteReport:
    below_break_even_spend: float   # enough data, ROAS under break-even
    zero_conversion_spend: float
    total_spend: float

    @property
    def wasted_share(self) -> Optional[float]:
        return (self.below_break_even_spend / self.total_spend) if self.total_spend else None


def wasted_spend(verdicts: list[Verdict], config: Config) -> WasteReport:
    below = sum(v.summary.spend for v in verdicts
                if v.classification in (CUT, WATCH))
    zero = sum(v.summary.spend for v in verdicts
               if v.summary.conversions <= 0
               and v.summary.spend >= config.min_spend_for_decision)
    return WasteReport(below_break_even_spend=below,
                       zero_conversion_spend=zero,
                       total_spend=sum(v.summary.spend for v in verdicts))


def analyse(records: list[CampaignRecord], config: Config) -> dict:
    """Convenience bundle used by reports and the CLI."""
    summaries = aggregate(records)
    verdicts = classify_all(summaries, config)
    return {
        "summaries": summaries,
        "verdicts": verdicts,
        "fatigue": detect_fatigue(summaries, records),
        "waste": wasted_spend(verdicts, config),
    }
