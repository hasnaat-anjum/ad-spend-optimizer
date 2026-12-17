"""Report renderers: terminal text, Markdown, JSON, CSV plan, HTML.

The HTML report is fully self-contained: inline CSS, no JavaScript, no
external assets, so it can be emailed or archived as a single file.
"""

from __future__ import annotations

import csv
import html
import io
import json
from typing import Any

from .alerts import Alert
from .metrics import (fmt_money, fmt_num, fmt_pct, fmt_ratio, totals_metrics)
from .models import CampaignSummary, Config
from .optimizer import Plan, Verdict, WasteReport, FatigueFlag


def platform_breakdown(summaries: list[CampaignSummary],
                       config: Config) -> list[dict[str, Any]]:
    by_platform: dict[str, list[CampaignSummary]] = {}
    for summary in summaries:
        by_platform.setdefault(summary.platform, []).append(summary)
    rows = []
    for platform, items in sorted(by_platform.items()):
        totals = totals_metrics(items, config)
        rows.append({
            "platform": platform, "campaigns": len(items),
            "spend": totals.spend, "revenue": totals.revenue,
            "conversions": totals.conversions, "roas": totals.roas,
            "cpa": totals.cpa, "profit": totals.profit,
        })
    rows.sort(key=lambda r: r["spend"], reverse=True)
    return rows


def top_bottom(verdicts: list[Verdict], limit: int = 3) -> tuple[list[Verdict], list[Verdict]]:
    judged = [v for v in verdicts if v.metrics.roas is not None
              and v.classification != "insufficient-data"]
    ranked = sorted(judged, key=lambda v: v.metrics.roas or 0, reverse=True)
    return ranked[:limit], list(reversed(ranked[-limit:])) if ranked else []


def analysis_dict(verdicts: list[Verdict], fatigue: list[FatigueFlag],
                  waste: WasteReport, alerts: list[Alert],
                  config: Config) -> dict[str, Any]:
    summaries = [v.summary for v in verdicts]
    totals = totals_metrics(summaries, config)
    return {
        "config": {**config.to_dict(), "break_even_roas": config.break_even_roas},
        "totals": {
            "spend": totals.spend, "impressions": totals.impressions,
            "clicks": totals.clicks, "conversions": totals.conversions,
            "revenue": totals.revenue, "ctr": totals.ctr, "cpc": totals.cpc,
            "cpm": totals.cpm, "cvr": totals.cvr, "cpa": totals.cpa,
            "roas": totals.roas, "aov": totals.aov, "profit": totals.profit,
        },
        "platforms": platform_breakdown(summaries, config),
        "campaigns": [
            {
                "platform": v.summary.platform, "campaign": v.summary.campaign,
                "classification": v.classification, "reasons": v.reasons,
                "spend": v.summary.spend, "impressions": v.summary.impressions,
                "clicks": v.summary.clicks, "conversions": v.summary.conversions,
                "revenue": v.summary.revenue, "ctr": v.metrics.ctr,
                "cpc": v.metrics.cpc, "cpm": v.metrics.cpm, "cvr": v.metrics.cvr,
                "cpa": v.metrics.cpa, "roas": v.metrics.roas,
                "aov": v.metrics.aov, "profit": v.metrics.profit,
                "frequency": v.summary.frequency,
            } for v in verdicts
        ],
        "fatigue": [{"campaign": f.summary.label, "reasons": f.reasons} for f in fatigue],
        "waste": {
            "below_break_even_spend": waste.below_break_even_spend,
            "zero_conversion_spend": waste.zero_conversion_spend,
            "wasted_share": waste.wasted_share,
        },
        "alerts": [{"severity": a.severity, "title": a.title, "detail": a.detail}
                   for a in alerts],
    }


def render_json(verdicts, fatigue, waste, alerts, config) -> str:
    return json.dumps(analysis_dict(verdicts, fatigue, waste, alerts, config), indent=2)


def _dashboard_lines(verdicts, fatigue, waste, alerts, config) -> list[str]:
    cur = config.currency
    summaries = [v.summary for v in verdicts]
    t = totals_metrics(summaries, config)
    lines = [
        "AD SPEND DASHBOARD",
        "=" * 60,
        f"Spend {fmt_money(t.spend, cur)} | Revenue {fmt_money(t.revenue, cur)} | "
        f"ROAS {fmt_ratio(t.roas)} (break-even {fmt_ratio(config.break_even_roas)}, "
        f"target {fmt_ratio(config.target_roas)})",
        f"Profit after ad spend (at {config.margin * 100:.0f}% margin): {fmt_money(t.profit, cur)}",
        f"Impressions {fmt_num(t.impressions)} | Clicks {fmt_num(t.clicks)} | "
        f"CTR {fmt_pct(t.ctr)} | CPC {fmt_money(t.cpc, cur)} | CPM {fmt_money(t.cpm, cur)}",
        f"Conversions {fmt_num(t.conversions)} | CVR {fmt_pct(t.cvr)} | "
        f"CPA {fmt_money(t.cpa, cur)} | AOV {fmt_money(t.aov, cur)}",
        f"Wasted spend (below break-even, enough data): "
        f"{fmt_money(waste.below_break_even_spend, cur)}"
        + (f" ({waste.wasted_share * 100:.0f}% of spend)" if waste.wasted_share is not None else "")
        + f" | zero-conversion spend {fmt_money(waste.zero_conversion_spend, cur)}",
        "",
        "PLATFORM BREAKDOWN",
        "-" * 60,
    ]
    for row in platform_breakdown(summaries, config):
        lines.append(
            f"{row['platform']:<10} {row['campaigns']} campaign(s) | "
            f"spend {fmt_money(row['spend'], cur)} | revenue {fmt_money(row['revenue'], cur)} | "
            f"ROAS {fmt_ratio(row['roas'])} | CPA {fmt_money(row['cpa'], cur)} | "
            f"profit {fmt_money(row['profit'], cur)}")
    lines += ["", "CAMPAIGNS (by spend)", "-" * 60]
    for v in verdicts:
        m, s = v.metrics, v.summary
        lines.append(
            f"[{v.classification.upper()}] {s.label} | spend {fmt_money(s.spend, cur)} | "
            f"ROAS {fmt_ratio(m.roas)} | CPA {fmt_money(m.cpa, cur)} | "
            f"CTR {fmt_pct(m.ctr)} | profit {fmt_money(m.profit, cur)}")
        for reason in v.reasons:
            lines.append(f"    - {reason}")
    top, bottom = top_bottom(verdicts)
    if top:
        lines += ["", "TOP CAMPAIGNS BY ROAS", "-" * 60]
        lines += [f"{v.summary.label}: ROAS {fmt_ratio(v.metrics.roas)}" for v in top]
        lines += ["", "BOTTOM CAMPAIGNS BY ROAS", "-" * 60]
        lines += [f"{v.summary.label}: ROAS {fmt_ratio(v.metrics.roas)}" for v in bottom]
    if fatigue:
        lines += ["", "AD FATIGUE WATCH", "-" * 60]
        for flag in fatigue:
            lines.append(f"{flag.summary.label}: " + "; ".join(flag.reasons))
    if alerts:
        lines += ["", "ALERTS", "-" * 60]
        lines += [f"[{a.severity.upper()}] {a.title} - {a.detail}" for a in alerts]
    return lines


def render_terminal(verdicts, fatigue, waste, alerts, config) -> str:
    return "\n".join(_dashboard_lines(verdicts, fatigue, waste, alerts, config))


def render_markdown(verdicts, fatigue, waste, alerts, config) -> str:
    cur = config.currency
    summaries = [v.summary for v in verdicts]
    t = totals_metrics(summaries, config)
    out = [
        "# Ad Spend Report", "",
        f"- **Spend:** {fmt_money(t.spend, cur)}  ",
        f"- **Revenue:** {fmt_money(t.revenue, cur)}  ",
        f"- **ROAS:** {fmt_ratio(t.roas)} (break-even {fmt_ratio(config.break_even_roas)}, "
        f"target {fmt_ratio(config.target_roas)})  ",
        f"- **Profit after ads** ({config.margin * 100:.0f}% margin): {fmt_money(t.profit, cur)}  ",
        f"- **CTR:** {fmt_pct(t.ctr)} | **CPC:** {fmt_money(t.cpc, cur)} | "
        f"**CPM:** {fmt_money(t.cpm, cur)} | **CPA:** {fmt_money(t.cpa, cur)} | "
        f"**AOV:** {fmt_money(t.aov, cur)}  ",
        f"- **Wasted spend:** {fmt_money(waste.below_break_even_spend, cur)} "
        f"(zero-conversion: {fmt_money(waste.zero_conversion_spend, cur)})",
        "", "## Platform breakdown", "",
        "| Platform | Campaigns | Spend | Revenue | ROAS | CPA | Profit |",
        "|---|---|---|---|---|---|---|",
    ]
    for row in platform_breakdown(summaries, config):
        out.append(
            f"| {row['platform']} | {row['campaigns']} | {fmt_money(row['spend'], cur)} | "
            f"{fmt_money(row['revenue'], cur)} | {fmt_ratio(row['roas'])} | "
            f"{fmt_money(row['cpa'], cur)} | {fmt_money(row['profit'], cur)} |")
    out += ["", "## Campaigns", "",
            "| Campaign | Platform | Verdict | Spend | ROAS | CPA | CTR | Profit | Why |",
            "|---|---|---|---|---|---|---|---|---|"]
    for v in verdicts:
        out.append(
            f"| {v.summary.campaign} | {v.summary.platform} | {v.classification} | "
            f"{fmt_money(v.summary.spend, cur)} | {fmt_ratio(v.metrics.roas)} | "
            f"{fmt_money(v.metrics.cpa, cur)} | {fmt_pct(v.metrics.ctr)} | "
            f"{fmt_money(v.metrics.profit, cur)} | {'; '.join(v.reasons)} |")
    if fatigue:
        out += ["", "## Ad fatigue watch", ""]
        out += [f"- **{f.summary.label}:** {'; '.join(f.reasons)}" for f in fatigue]
    if alerts:
        out += ["", "## Alerts", ""]
        out += [f"- **[{a.severity}] {a.title}** - {a.detail}" for a in alerts]
    out += ["", "_Estimates from exported data; not a guarantee of future results._"]
    return "\n".join(out) + "\n"


def render_plan_terminal(plan: Plan, config: Config) -> str:
    cur = config.currency
    lines = [
        "BUDGET REALLOCATION PLAN", "=" * 60,
        f"Total budget {fmt_money(plan.total_budget, cur)} "
        f"(current spend {fmt_money(plan.current_total, cur)}"
        + (f", unallocated {fmt_money(plan.unallocated, cur)}" if plan.unallocated > 0.005 else "")
        + ")",
        f"Expected revenue {fmt_money(plan.expected_revenue, cur)} "
        f"(now {fmt_money(plan.current_revenue, cur)}) | "
        f"expected profit {fmt_money(plan.expected_profit, cur)} "
        f"(now {fmt_money(plan.current_profit, cur)})",
        "Extra spend is haircut to 85% efficiency for diminishing returns.",
        "", "MOVES", "-" * 60,
    ]
    for row in sorted(plan.rows, key=lambda r: r.change):
        pct = f"{row.change_pct * 100:+.0f}%" if row.change_pct is not None else "new"
        lines.append(
            f"{row.verdict.summary.label} [{row.verdict.classification}]: "
            f"{fmt_money(row.current, cur)} -> {fmt_money(row.proposed, cur)} "
            f"({fmt_money(row.change, cur)}, {pct}) | expected revenue "
            f"{fmt_money(row.expected_revenue, cur)}")
    return "\n".join(lines)


def render_plan_csv(plan: Plan) -> str:
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(["platform", "campaign", "classification", "current_spend",
                     "proposed_spend", "change", "change_pct",
                     "expected_revenue", "expected_profit", "action", "reason"])
    actions = {"scale": "increase budget", "keep": "hold budget",
               "watch": "reduce budget", "cut": "pause or halve",
               "insufficient-data": "keep testing"}
    for row in plan.rows:
        writer.writerow([
            row.verdict.summary.platform, row.verdict.summary.campaign,
            row.verdict.classification, f"{row.current:.2f}",
            f"{row.proposed:.2f}", f"{row.change:.2f}",
            f"{row.change_pct * 100:.1f}" if row.change_pct is not None else "",
            f"{row.expected_revenue:.2f}", f"{row.expected_profit:.2f}",
            actions.get(row.verdict.classification, ""),
            "; ".join(row.verdict.reasons),
        ])
    return buffer.getvalue()


def render_html(verdicts, fatigue, waste, alerts, config) -> str:
    cur = config.currency
    summaries = [v.summary for v in verdicts]
    t = totals_metrics(summaries, config)
    esc = html.escape
    campaign_rows = "".join(
        f"<tr><td>{esc(v.summary.campaign)}</td><td>{esc(v.summary.platform)}</td>"
        f"<td><span class='badge {esc(v.classification)}'>{esc(v.classification)}</span></td>"
        f"<td>{fmt_money(v.summary.spend, cur)}</td><td>{fmt_ratio(v.metrics.roas)}</td>"
        f"<td>{fmt_money(v.metrics.cpa, cur)}</td><td>{fmt_pct(v.metrics.ctr)}</td>"
        f"<td>{fmt_money(v.metrics.profit, cur)}</td>"
        f"<td>{esc('; '.join(v.reasons))}</td></tr>"
        for v in verdicts)
    platform_rows = "".join(
        f"<tr><td>{esc(r['platform'])}</td><td>{r['campaigns']}</td>"
        f"<td>{fmt_money(r['spend'], cur)}</td><td>{fmt_money(r['revenue'], cur)}</td>"
        f"<td>{fmt_ratio(r['roas'])}</td><td>{fmt_money(r['profit'], cur)}</td></tr>"
        for r in platform_breakdown(summaries, config))
    alert_items = "".join(
        f"<li><strong>[{esc(a.severity)}] {esc(a.title)}</strong> - {esc(a.detail)}</li>"
        for a in alerts) or "<li>No alerts.</li>"
    fatigue_items = "".join(
        f"<li><strong>{esc(f.summary.label)}:</strong> {esc('; '.join(f.reasons))}</li>"
        for f in fatigue) or "<li>No fatigue flags.</li>"
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<title>Ad Spend Report</title>
<style>
body{{font-family:system-ui,Arial,sans-serif;margin:2rem;color:#14213d;background:#f7f9fc}}
h1{{color:#0a1931}} table{{border-collapse:collapse;background:#fff;width:100%}}
th,td{{border:1px solid #d7dee8;padding:.45rem .6rem;text-align:left;font-size:.92rem}}
th{{background:#0a1931;color:#fff}} .cards{{display:flex;gap:1rem;flex-wrap:wrap}}
.card{{background:#fff;border:1px solid #d7dee8;border-radius:8px;padding:1rem;min-width:150px}}
.card b{{display:block;font-size:1.3rem;color:#0a1931}}
.badge{{padding:.1rem .45rem;border-radius:999px;background:#e8edf5;font-size:.8rem}}
.badge.scale{{background:#d7f2df}} .badge.cut{{background:#f9d7d7}}
.badge.watch{{background:#fdeec9}} .badge.keep{{background:#dbeafe}}
</style></head><body>
<h1>Ad Spend Report</h1>
<div class="cards">
<div class="card">Spend<b>{fmt_money(t.spend, cur)}</b></div>
<div class="card">Revenue<b>{fmt_money(t.revenue, cur)}</b></div>
<div class="card">ROAS<b>{fmt_ratio(t.roas)}</b>break-even {fmt_ratio(config.break_even_roas)}</div>
<div class="card">Profit after ads<b>{fmt_money(t.profit, cur)}</b>at {config.margin * 100:.0f}% margin</div>
<div class="card">Wasted spend<b>{fmt_money(waste.below_break_even_spend, cur)}</b></div>
</div>
<h2>Platform breakdown</h2>
<table><tr><th>Platform</th><th>Campaigns</th><th>Spend</th><th>Revenue</th><th>ROAS</th><th>Profit</th></tr>
{platform_rows}</table>
<h2>Campaigns</h2>
<table><tr><th>Campaign</th><th>Platform</th><th>Verdict</th><th>Spend</th><th>ROAS</th>
<th>CPA</th><th>CTR</th><th>Profit</th><th>Why</th></tr>
{campaign_rows}</table>
<h2>Ad fatigue watch</h2><ul>{fatigue_items}</ul>
<h2>Alerts</h2><ul>{alert_items}</ul>
<p><em>Estimates from exported data; not a guarantee of future results.</em></p>
</body></html>
"""
