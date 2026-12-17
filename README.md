# Ad Spend Optimizer

**Scale your winning ads, cut the losers, and reallocate one budget across Meta, Google and TikTok — from plain CSV exports. No API keys, no account connections, no subscription.**

A free, local, production-grade CLI for freelancers, media buyers, e-commerce sellers and small businesses who run ads on more than one platform and currently decide budgets by gut feeling or scattered spreadsheets.

## The problem it fills

- Cross-platform ad optimizers are almost all paid SaaS (commonly around **$89/month** and up), and they demand OAuth access to your ad accounts.
- Free tools are usually single-platform ROAS/CPA calculators: one campaign at a time, no memory, no budget plan.
- Platform dashboards each show only their own slice, so "move $300 from TikTok to Google" decisions happen blind.

Ad Spend Optimizer works from the CSV exports every platform already gives you. Your data never leaves your machine, there is nothing to connect, and it remembers your campaigns, settings and period snapshots between runs.

## Features

- **Import** CSV exports from **Meta Ads, Google Ads, TikTok Ads** plus a generic format. Platform auto-detection from headers (or filename), tolerant numbers (`$1,234.56`, `2.5%`, `--`, `1.2k`), duplicate rows skipped on re-import, and bad rows reported without killing the import.
- **Metrics per campaign and overall:** CTR, CPC, CPM, CVR, CPA, ROAS, AOV, profit at your gross margin, break-even ROAS (`1 / margin`), break-even CPA and target CPA.
- **Clear verdicts** for every campaign — `scale`, `keep`, `watch`, `cut`, `insufficient-data` — each with a plain-English reason.
- **Budget reallocation plan:** give it a total budget (or keep today's total) and get proposed spend per campaign with safety caps (winners max +30%, losers paused or halved, test campaigns keep a minimum budget), plus expected revenue/profit with a diminishing-returns haircut on extra spend.
- **Ad fatigue detection:** frequency ≥ 3 with CTR below your account median, or CTR declining across dated rows.
- **Wasted-spend estimate:** spend sitting in below break-even campaigns with enough data to judge, and zero-conversion spend.
- **Severity-ranked alerts**, platform breakdown, top/bottom campaigns.
- **Period snapshots & compare:** save this week, compare against last week (spend / ROAS / CPA / profit deltas). Stored in an atomic JSON store with automatic `.bak` backup.
- **Exports:** terminal dashboard, Markdown report, JSON, CSV action plan, and a self-contained HTML report (inline CSS, no JavaScript, email-safe).
- **Zero dependencies:** Python 3.9+ standard library only.

## Quick start

```bash
git clone https://github.com/hasnaat-anjum/ad-spend-optimizer.git
cd ad-spend-optimizer

# See it work on built-in sample data (nothing is saved):
python3 main.py demo

# Import your own exports (platform is auto-detected):
python3 main.py import meta-export.csv google-export.csv tiktok-export.csv

# Set your real gross margin once (drives break-even ROAS):
python3 main.py config --margin 40 --target-roas 3.5

python3 main.py analyze            # dashboard: verdicts, alerts, waste
python3 main.py plan --budget 5000 # how to split a $5,000 budget
python3 main.py export --format html --output report.html
```

Sample exports for all three platforms live in [`examples/`](examples/), along with a generated [sample report](examples/sample-report.md), [sample plan](examples/sample-plan.csv) and [sample HTML report](examples/sample-report.html).

## CSV format per platform

You do not need to rename columns — common export headers are recognised automatically:

| Field | Meta Ads | Google Ads | TikTok Ads | Generic |
|---|---|---|---|---|
| Campaign | `Campaign name` | `Campaign` | `Campaign name` | `campaign` |
| Date | `Reporting starts` | `Day` | `Date` | `date` |
| Spend | `Amount spent (USD)` | `Cost` | `Cost` | `spend` |
| Impressions | `Impressions` | `Impr.` | `Impressions` | `impressions` |
| Clicks | `Link clicks` (preferred) | `Clicks` | `Clicks` | `clicks` |
| Conversions | `Results` | `Conversions` | `Conversions` | `conversions` |
| Revenue | `Purchases conversion value` | `Conv. value` | `Total conversion value` | `revenue` |
| Reach / Frequency | `Reach`, `Frequency` | — | `Reach`, `Frequency` | `reach`, `frequency` |

Notes: if there is no revenue column but a ROAS column exists, revenue is derived as `spend × ROAS`. A generic file may include a `platform` column. Total rows are skipped. Force a platform with `import --platform meta|google|tiktok|generic`.

## Commands

| Command | What it does |
|---|---|
| `demo [--save]` | Analyse built-in sample data (7 campaigns, 3 platforms) |
| `import <files...> [--platform X]` | Import CSV export(s), skipping duplicates |
| `add --platform … --campaign … --spend …` | Add one campaign manually |
| `list` | Stored campaigns and record count |
| `analyze` / `dashboard` | Metrics, verdicts, platform breakdown, alerts |
| `plan [--budget N] [--csv]` | Budget reallocation plan with expected results |
| `alerts` | Severity-ranked alerts only |
| `export --format terminal\|markdown\|json\|csv\|html [--output FILE]` | Export a report / action plan |
| `snapshot [--label NAME]` | Save current totals as a period snapshot |
| `history` | List snapshots |
| `compare <older> <newer>` | Spend/ROAS/CPA/profit deltas between snapshots |
| `config [--margin 40] [--target-roas 3.5] …` | Show or change settings |
| `reset --yes` | Delete records and snapshots (config kept) |

Data is stored in `~/.ad-spend-optimizer/store.json` (override with `--data-dir PATH` before or after the command, or the `AD_SPEND_OPTIMIZER_DATA_DIR` environment variable).

## How classification works

With margin 40%, break-even ROAS is `1 / 0.40 = 2.50x`. Defaults are configurable (`config --min-spend`, `--target-roas`, …):

| Verdict | Rule |
|---|---|
| `insufficient-data` | Spend below the decision threshold (default $50) — keep testing |
| `cut` | Zero conversions on real spend, or ROAS below 0.8 × break-even |
| `watch` | ROAS between 0.8 × break-even and break-even — nearly there, fix or trim |
| `keep` | ROAS at/above break-even but below target, or too few conversions to trust scaling |
| `scale` | ROAS at/above target with at least 5 conversions |

## How the budget plan works

1. Desired spend per verdict: scale +30% (hard cap), keep unchanged, watch −25%, cut paused (zero conversions / hopeless ROAS) or halved, insufficient-data protected at a minimum test budget (default $20).
2. If desired spend exceeds your budget, everything shrinks proportionally and the test budget is restored from the largest allocation. If there is spare budget, keepers absorb up to +10%, then test campaigns; anything still left is reported as unallocated rather than forced into capped campaigns.
3. Expected revenue assumes spend up to today's level earns today's ROAS, while **extra** spend earns only 85% of it (diminishing returns as audiences saturate). Expected profit applies your margin.

## Demo

`python3 main.py demo` uses round numbers you can verify by hand (margin 40%, break-even 2.50x, target 3.00x):

- 7 campaigns across Meta/Google/TikTok: **$3,630 spend, $12,980 revenue, ROAS 3.58x, profit $1,562**
- 4 × `scale`, 2 × `cut` (one zero-conversion with ad fatigue), 1 × `insufficient-data`
- Wasted spend: **$900 (25% of spend)**
- Same-budget plan: expected revenue **$14,835.86**, expected profit **$2,304.34**

## Project structure

```
ad-spend-optimizer/
├── main.py                     # entry point
├── ad_spend_optimizer/
│   ├── models.py               # campaign records, config, aggregation
│   ├── metrics.py              # CTR/CPC/CPM/CVR/CPA/ROAS/AOV/profit
│   ├── importers.py            # Meta/Google/TikTok/generic CSV parsing
│   ├── optimizer.py            # classification, plan, fatigue, waste
│   ├── alerts.py               # severity-ranked alerts
│   ├── reports.py              # terminal/Markdown/JSON/CSV/HTML
│   ├── store.py                # atomic JSON store + snapshots
│   ├── demo.py                 # built-in sample dataset
│   └── cli.py                  # argparse subcommands
├── examples/                   # sample CSVs + generated reports
└── tests/                      # 95 unittest tests
```

## Tests

```bash
python3 -m unittest discover -s tests -v
```

## Technologies

Python 3.9+ standard library only (`argparse`, `csv`, `json`, `dataclasses`, `statistics`, `unittest`). No packages to install; `requirements.txt` is intentionally empty of dependencies.

## Limitations

- Estimates, not guarantees: the plan extrapolates from exported history, and real results depend on creative, landing pages, seasonality and auction changes.
- Revenue quality depends on your platform tracking (pixel/CAPI/UTMs); garbage in, garbage out.
- One margin and target ROAS apply account-wide; per-product margins are not modelled.
- Reach/frequency are only as good as the export; Google Ads does not export them per campaign in the same way.
- It advises budget moves; it does not change anything inside your ad accounts (by design — no account access).

## License

MIT — see [LICENSE](LICENSE). Built by [Hasnaat Anjum](https://github.com/hasnaat-anjum) as Day 38 of a daily open-source project series (Digital Marketing).
