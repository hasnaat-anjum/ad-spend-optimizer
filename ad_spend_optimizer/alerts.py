"""Severity-ranked alerts derived from verdicts, fatigue and waste."""

from __future__ import annotations

from dataclasses import dataclass

from .metrics import fmt_money, fmt_ratio
from .models import Config
from .optimizer import CUT, INSUFFICIENT, SCALE, FatigueFlag, Verdict, WasteReport

SEVERITY_ORDER = {"critical": 0, "warning": 1, "info": 2}


@dataclass
class Alert:
    severity: str          # critical | warning | info
    title: str
    detail: str
    spend_at_stake: float = 0.0


def build_alerts(verdicts: list[Verdict], fatigue: list[FatigueFlag],
                 waste: WasteReport, config: Config) -> list[Alert]:
    alerts: list[Alert] = []
    cur = config.currency
    for verdict in verdicts:
        s, m = verdict.summary, verdict.metrics
        if verdict.classification == CUT and s.conversions <= 0:
            alerts.append(Alert(
                "critical", f"Zero conversions: {s.label}",
                f"{fmt_money(s.spend, cur)} spent, no conversions. Pause or fix tracking/landing page.",
                s.spend))
        elif verdict.classification == CUT:
            alerts.append(Alert(
                "critical", f"Losing money: {s.label}",
                f"ROAS {fmt_ratio(m.roas)} vs break-even {fmt_ratio(config.break_even_roas)}; "
                f"profit {fmt_money(m.profit, cur)} on {fmt_money(s.spend, cur)} spend.",
                s.spend))
        elif verdict.classification == SCALE:
            alerts.append(Alert(
                "info", f"Scale opportunity: {s.label}",
                f"ROAS {fmt_ratio(m.roas)} beats target {fmt_ratio(config.target_roas)}. "
                "Consider up to +30% budget, watching CPA as it scales.",
                s.spend))
        if m.cpa is not None and m.target_cpa is not None and m.cpa > m.target_cpa \
                and verdict.classification not in (CUT, INSUFFICIENT):
            alerts.append(Alert(
                "warning", f"CPA above target: {s.label}",
                f"CPA {fmt_money(m.cpa, cur)} vs target CPA {fmt_money(m.target_cpa, cur)} "
                f"(break-even CPA {fmt_money(m.break_even_cpa, cur)}).",
                s.spend))
    for flag in fatigue:
        alerts.append(Alert(
            "warning", f"Possible ad fatigue: {flag.summary.label}",
            "; ".join(flag.reasons) + ". Refresh creative or widen the audience.",
            flag.summary.spend))
    share = waste.wasted_share
    if share is not None and share >= 0.20 and waste.below_break_even_spend > 0:
        alerts.append(Alert(
            "warning", "High wasted spend",
            f"{fmt_money(waste.below_break_even_spend, cur)} ({share * 100:.0f}% of spend) "
            "sits in below break-even campaigns with enough data to judge.",
            waste.below_break_even_spend))
    alerts.sort(key=lambda a: (SEVERITY_ORDER.get(a.severity, 3), -a.spend_at_stake))
    return alerts
