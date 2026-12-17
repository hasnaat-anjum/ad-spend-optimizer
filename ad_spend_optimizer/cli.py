"""Command-line interface.

Examples:
  python main.py demo
  python main.py import examples/meta-ads.csv examples/google-ads.csv
  python main.py analyze
  python main.py plan --budget 5000
  python main.py export --format html --output report.html
  python main.py config --margin 0.35 --target-roas 3.5
Data lives in ~/.ad-spend-optimizer (override with --data-dir or the
AD_SPEND_OPTIMIZER_DATA_DIR environment variable).
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Optional

from . import __version__
from .alerts import build_alerts
from .demo import demo_records
from .importers import normalise_platform, parse_csv_file
from .metrics import fmt_money, fmt_ratio
from .models import CampaignRecord, Config, aggregate
from .optimizer import analyse, build_plan
from .reports import (render_html, render_json, render_markdown,
                      render_plan_csv, render_plan_terminal, render_terminal)
from .store import Store, compare_snapshots, resolve_data_dir


def _analysis(store: Store):
    result = analyse(store.records, store.config)
    alerts = build_alerts(result["verdicts"], result["fatigue"],
                          result["waste"], store.config)
    return result, alerts


def _require_data(store: Store) -> bool:
    if store.records:
        return True
    print("No campaign data yet. Run `demo` to see sample data, or "
          "`import <file.csv>` with an ad platform export.")
    return False


def cmd_demo(args, store: Store) -> int:
    records = demo_records()
    if args.save:
        added, dupes = store.add_records(records)
        print(f"Saved demo data: {added} added, {dupes} duplicates skipped.\n")
    config = store.config
    result = analyse(records, config)
    alerts = build_alerts(result["verdicts"], result["fatigue"], result["waste"], config)
    print(render_terminal(result["verdicts"], result["fatigue"],
                          result["waste"], alerts, config))
    print()
    print(render_plan_terminal(build_plan(result["verdicts"], config), config))
    return 0


def cmd_import(args, store: Store) -> int:
    exit_code = 0
    for filename in args.files:
        path = Path(filename)
        if not path.exists():
            print(f"{filename}: file not found")
            exit_code = 1
            continue
        result = parse_csv_file(path, platform=args.platform)
        added, dupes = store.add_records(result.records)
        print(f"{filename}: platform={result.platform}, rows={result.rows_seen}, "
              f"imported={added}, duplicates skipped={dupes}, "
              f"skipped rows={result.rows_skipped}, errors={len(result.errors)}")
        for error in result.errors:
            print(f"  ! {error}")
    return exit_code


def cmd_add(args, store: Store) -> int:
    record = CampaignRecord(
        platform=normalise_platform(args.platform), campaign=args.campaign,
        spend=args.spend, impressions=args.impressions, clicks=args.clicks,
        conversions=args.conversions, revenue=args.revenue, date=args.date,
        reach=args.reach, frequency=args.frequency, daily_budget=args.daily_budget)
    added, dupes = store.add_records([record])
    print("Added." if added else "Duplicate row skipped (already stored).")
    return 0


def cmd_list(args, store: Store) -> int:
    if not _require_data(store):
        return 0
    cur = store.config.currency
    for summary in aggregate(store.records):
        print(f"{summary.label}: {summary.row_count} row(s), "
              f"spend {fmt_money(summary.spend, cur)}, "
              f"revenue {fmt_money(summary.revenue, cur)}, "
              f"conversions {summary.conversions:g}")
    print(f"Total: {len(store.records)} record(s).")
    return 0


def cmd_analyze(args, store: Store) -> int:
    if not _require_data(store):
        return 0
    result, alerts = _analysis(store)
    print(render_terminal(result["verdicts"], result["fatigue"],
                          result["waste"], alerts, store.config))
    return 0


def cmd_plan(args, store: Store) -> int:
    if not _require_data(store):
        return 0
    result, _ = _analysis(store)
    plan = build_plan(result["verdicts"], store.config, total_budget=args.budget)
    if args.csv:
        print(render_plan_csv(plan), end="")
    else:
        print(render_plan_terminal(plan, store.config))
    return 0


def cmd_alerts(args, store: Store) -> int:
    if not _require_data(store):
        return 0
    _, alerts = _analysis(store)
    if not alerts:
        print("No alerts. Everything looks healthy.")
    for alert in alerts:
        print(f"[{alert.severity.upper()}] {alert.title} - {alert.detail}")
    return 0


def cmd_export(args, store: Store) -> int:
    if not _require_data(store):
        return 0
    result, alerts = _analysis(store)
    verdicts, fatigue, waste = result["verdicts"], result["fatigue"], result["waste"]
    if args.format == "markdown":
        content = render_markdown(verdicts, fatigue, waste, alerts, store.config)
    elif args.format == "json":
        content = render_json(verdicts, fatigue, waste, alerts, store.config)
    elif args.format == "html":
        content = render_html(verdicts, fatigue, waste, alerts, store.config)
    elif args.format == "csv":
        content = render_plan_csv(build_plan(verdicts, store.config, args.budget))
    else:
        content = render_terminal(verdicts, fatigue, waste, alerts, store.config)
    if args.output:
        Path(args.output).write_text(content, encoding="utf-8")
        print(f"Wrote {args.format} export to {args.output}")
    else:
        print(content)
    return 0


def cmd_snapshot(args, store: Store) -> int:
    if not _require_data(store):
        return 0
    snap = store.take_snapshot(args.label)
    cur = store.config.currency
    print(f"Snapshot #{snap['id']} '{snap['label']}' saved: "
          f"spend {fmt_money(snap['spend'], cur)}, ROAS {fmt_ratio(snap['roas'])}, "
          f"CPA {fmt_money(snap['cpa'], cur)}, profit {fmt_money(snap['profit'], cur)}")
    return 0


def cmd_history(args, store: Store) -> int:
    if not store.snapshots:
        print("No snapshots yet. Run `snapshot --label week-1` after importing data.")
        return 0
    cur = store.config.currency
    for snap in store.snapshots:
        print(f"#{snap['id']} {snap['label']} ({snap['created_at']}): "
              f"spend {fmt_money(snap['spend'], cur)}, "
              f"revenue {fmt_money(snap['revenue'], cur)}, "
              f"ROAS {fmt_ratio(snap['roas'])}, CPA {fmt_money(snap['cpa'], cur)}")
    return 0


def cmd_compare(args, store: Store) -> int:
    older = store.find_snapshot(args.older)
    newer = store.find_snapshot(args.newer)
    if older is None or newer is None:
        print("Snapshot not found. Run `history` to see ids and labels.")
        return 1
    cur = store.config.currency
    print(f"Comparing '{older['label']}' -> '{newer['label']}'")
    labels = {"spend": "Spend", "revenue": "Revenue", "conversions": "Conversions",
              "roas": "ROAS", "cpa": "CPA", "profit": "Profit"}
    for key, delta in compare_snapshots(older, newer).items():
        def show(value):
            if value is None:
                return "n/a"
            if key == "roas":
                return fmt_ratio(value)
            if key == "conversions":
                return f"{value:g}"
            return fmt_money(value, cur)
        pct = (f" ({delta['change_pct']:+.1f}%)"
               if delta["change_pct"] is not None else "")
        print(f"{labels[key]}: {show(delta['old'])} -> {show(delta['new'])} "
              f"({show(delta['change'])}{pct})")
    return 0


def cmd_config(args, store: Store) -> int:
    changed = False
    if args.margin is not None:
        # Accept 0.40 or 40 (percent) for convenience.
        store.config.margin = args.margin / 100.0 if args.margin > 1 else args.margin
        changed = True
    if args.target_roas is not None:
        store.config.target_roas = args.target_roas
        changed = True
    if args.min_spend is not None:
        store.config.min_spend_for_decision = args.min_spend
        changed = True
    if args.min_test_budget is not None:
        store.config.min_test_budget = args.min_test_budget
        changed = True
    if args.currency is not None:
        store.config.currency = args.currency
        changed = True
    try:
        store.config.validate()
    except ValueError as exc:
        print(f"Invalid config: {exc}")
        return 1
    if changed:
        store.save()
    cfg = store.config
    print(f"margin={cfg.margin * 100:.0f}% (break-even ROAS {cfg.break_even_roas:.2f}x), "
          f"target ROAS={cfg.target_roas:.2f}x, "
          f"min spend for decision={fmt_money(cfg.min_spend_for_decision, cfg.currency)}, "
          f"min test budget={fmt_money(cfg.min_test_budget, cfg.currency)}, "
          f"currency={cfg.currency}")
    return 0


def cmd_reset(args, store: Store) -> int:
    if not args.yes:
        print("This deletes all stored records and snapshots. "
              "Re-run with --yes to confirm.")
        return 1
    store.reset()
    print("All records and snapshots cleared. Config kept.")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="ad-spend-optimizer",
        description="Cross-platform ad spend analysis from CSV exports "
                    "(Meta / Google / TikTok). No API keys needed.")
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    parser.add_argument("--data-dir", default=None,
                        help="where to store data (default ~/.ad-spend-optimizer)")
    # Allow --data-dir after the subcommand too.
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--data-dir", default=argparse.SUPPRESS,
                        help="where to store data")
    sub = parser.add_subparsers(dest="command")

    p = sub.add_parser("demo", parents=[common], help="analyse built-in sample data")
    p.add_argument("--save", action="store_true", help="also save demo data to the store")
    p.set_defaults(func=cmd_demo)

    p = sub.add_parser("import", parents=[common], help="import CSV export(s)")
    p.add_argument("files", nargs="+")
    p.add_argument("--platform", choices=["meta", "google", "tiktok", "generic"],
                   default=None, help="force platform instead of auto-detect")
    p.set_defaults(func=cmd_import)

    p = sub.add_parser("add", parents=[common], help="add one campaign manually")
    p.add_argument("--platform", required=True)
    p.add_argument("--campaign", required=True)
    p.add_argument("--spend", type=float, required=True)
    p.add_argument("--impressions", type=int, default=0)
    p.add_argument("--clicks", type=int, default=0)
    p.add_argument("--conversions", type=float, default=0)
    p.add_argument("--revenue", type=float, default=0)
    p.add_argument("--date", default=None, help="YYYY-MM-DD")
    p.add_argument("--reach", type=int, default=None)
    p.add_argument("--frequency", type=float, default=None)
    p.add_argument("--daily-budget", type=float, default=None)
    p.set_defaults(func=cmd_add)

    sub.add_parser("list", parents=[common], help="list stored campaigns").set_defaults(func=cmd_list)
    for name in ("analyze", "dashboard"):
        sub.add_parser(name, parents=[common],
                       help="dashboard: metrics, verdicts, alerts").set_defaults(func=cmd_analyze)

    p = sub.add_parser("plan", parents=[common], help="budget reallocation plan")
    p.add_argument("--budget", type=float, default=None,
                   help="total budget (default: current total spend)")
    p.add_argument("--csv", action="store_true", help="print the plan as CSV")
    p.set_defaults(func=cmd_plan)

    sub.add_parser("alerts", parents=[common], help="severity-ranked alerts").set_defaults(func=cmd_alerts)

    p = sub.add_parser("export", parents=[common], help="export a report")
    p.add_argument("--format", choices=["terminal", "markdown", "json", "csv", "html"],
                   default="markdown")
    p.add_argument("--output", default=None, help="write to file instead of stdout")
    p.add_argument("--budget", type=float, default=None, help="budget for CSV plan export")
    p.set_defaults(func=cmd_export)

    p = sub.add_parser("snapshot", parents=[common], help="save a period snapshot")
    p.add_argument("--label", default=None)
    p.set_defaults(func=cmd_snapshot)

    sub.add_parser("history", parents=[common], help="list snapshots").set_defaults(func=cmd_history)

    p = sub.add_parser("compare", parents=[common], help="compare two snapshots")
    p.add_argument("older", help="snapshot id or label")
    p.add_argument("newer", help="snapshot id or label")
    p.set_defaults(func=cmd_compare)

    p = sub.add_parser("config", parents=[common], help="show or change settings")
    p.add_argument("--margin", type=float, default=None, help="gross margin, 0.40 or 40")
    p.add_argument("--target-roas", type=float, default=None)
    p.add_argument("--min-spend", type=float, default=None)
    p.add_argument("--min-test-budget", type=float, default=None)
    p.add_argument("--currency", default=None)
    p.set_defaults(func=cmd_config)

    p = sub.add_parser("reset", parents=[common], help="delete records and snapshots")
    p.add_argument("--yes", action="store_true")
    p.set_defaults(func=cmd_reset)
    return parser


def main(argv: Optional[list[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not hasattr(args, "func"):
        parser.print_help()
        return 0
    store = Store(resolve_data_dir(getattr(args, "data_dir", None)))
    return args.func(args, store)


if __name__ == "__main__":
    sys.exit(main())
