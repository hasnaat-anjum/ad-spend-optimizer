"""CSV import for Meta Ads, Google Ads, TikTok Ads and generic exports.

Each platform names its columns differently, so headers are normalised and
matched against alias tables. Numbers are parsed tolerantly ("$1,234.56",
"2.5%", "--", "(50.00)" accounting negatives, "1.2k"). Bad rows are collected
as errors instead of aborting the whole import.
"""

from __future__ import annotations

import csv
import io
import re
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Optional

from .models import CampaignRecord

# Normalised header -> record field. Normalisation: lowercase, alphanumerics
# only, so "Amount spent (USD)", "amount_spent" and "AmountSpent" all match.
ALIASES: dict[str, str] = {
    # campaign
    "campaign": "campaign", "campaignname": "campaign", "adgroup": "campaign",
    "name": "campaign",
    # platform
    "platform": "platform", "channel": "platform", "source": "platform",
    "network": "platform",
    # date / period
    "date": "date", "day": "date", "reportingstarts": "date",
    "startdate": "date", "period": "date",
    # spend
    "spend": "spend", "amountspent": "spend", "amountspentusd": "spend",
    "cost": "spend", "totalcost": "spend", "adspend": "spend",
    # impressions / clicks
    "impressions": "impressions", "impr": "impressions",
    "clicks": "clicks", "linkclicks": "link_clicks",
    "clicksall": "clicks",
    # conversions / revenue
    "conversions": "conversions", "results": "conversions",
    "purchases": "conversions", "orders": "conversions",
    "conversion": "conversions",
    "revenue": "revenue", "conversionvalue": "revenue",
    "convvalue": "revenue", "purchasesconversionvalue": "revenue",
    "totalconversionvalue": "revenue", "sales": "revenue",
    "purchasevalue": "revenue", "value": "revenue",
    # roas (used to derive revenue when no revenue column exists)
    "roas": "roas", "purchaseroas": "roas", "convvaluecost": "roas",
    "websitepurchaseroas": "roas",
    # reach / frequency / budget
    "reach": "reach", "frequency": "frequency", "freq": "frequency",
    "dailybudget": "daily_budget", "budget": "daily_budget",
    "campaigndailybudget": "daily_budget",
}

# Header fingerprints used to auto-detect the exporting platform.
PLATFORM_FINGERPRINTS: dict[str, set[str]] = {
    "meta": {"amountspent", "amountspentusd", "linkclicks",
             "purchasesconversionvalue", "reportingstarts"},
    "google": {"impr", "convvalue", "convvaluecost"},
    "tiktok": {"totalconversionvalue"},
}

PLATFORM_ALIASES = {
    "facebook": "meta", "fb": "meta", "instagram": "meta", "metaads": "meta",
    "googleads": "google", "adwords": "google", "youtube": "google",
    "tiktokads": "tiktok", "tt": "tiktok",
}

_DATE_FORMATS = ("%Y-%m-%d", "%d/%m/%Y", "%m/%d/%Y", "%d-%m-%Y",
                 "%Y/%m/%d", "%d %b %Y", "%b %d, %Y", "%d %B %Y")


@dataclass
class ImportResult:
    records: list[CampaignRecord] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    platform: str = "generic"
    rows_seen: int = 0
    rows_skipped: int = 0


def normalise_header(header: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (header or "").strip().lower())


def normalise_platform(name: Optional[str]) -> str:
    if not name:
        return "generic"
    key = normalise_header(name)
    if key in ("meta", "google", "tiktok", "generic"):
        return key
    return PLATFORM_ALIASES.get(key, key or "generic")


def parse_number(raw: object) -> Optional[float]:
    """Tolerant number parsing; returns None for blanks/dashes/garbage."""
    if raw is None:
        return None
    if isinstance(raw, (int, float)):
        return float(raw)
    text = str(raw).strip()
    if not text or text in ("-", "--", "—", "n/a", "N/A"):
        return None
    negative = text.startswith("(") and text.endswith(")")
    text = text.strip("()").replace(",", "").replace("$", "").replace("€", "")
    text = text.replace("£", "").replace("%", "").strip()
    multiplier = 1.0
    if text and text[-1].lower() in ("k", "m"):
        multiplier = 1_000.0 if text[-1].lower() == "k" else 1_000_000.0
        text = text[:-1]
    try:
        value = float(text) * multiplier
    except ValueError:
        return None
    return -value if negative else value


def parse_date(raw: object) -> Optional[str]:
    if raw is None:
        return None
    text = str(raw).strip()
    if not text:
        return None
    # Period ranges like "2026-12-01 - 2026-12-07": keep the start date.
    text = re.split(r"\s+-\s+", text)[0].strip()
    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(text, fmt).date().isoformat()
        except ValueError:
            continue
    return None


def detect_platform(headers: list[str], filename: str = "") -> str:
    normalised = {normalise_header(h) for h in headers}
    best, best_score = "generic", 0
    for platform, fingerprint in PLATFORM_FINGERPRINTS.items():
        score = len(normalised & fingerprint)
        if score > best_score:
            best, best_score = platform, score
    if best != "generic":
        return best
    lowered = filename.lower()
    for platform in ("meta", "google", "tiktok"):
        if platform in lowered or (platform == "meta" and "facebook" in lowered):
            return platform
    return "generic"


def parse_csv_text(text: str, platform: Optional[str] = None,
                   filename: str = "") -> ImportResult:
    """Parse CSV text into records. ``platform`` overrides auto-detection."""
    # Exports sometimes start with a UTF-8 BOM or a title line; csv handles
    # the BOM via utf-8-sig at read time, and we skip leading blank lines.
    lines = [ln for ln in text.lstrip("\ufeff").splitlines() if ln.strip()]
    if not lines:
        return ImportResult(errors=["file is empty"])
    reader = csv.DictReader(io.StringIO("\n".join(lines)))
    headers = reader.fieldnames or []
    field_by_header: dict[str, str] = {}
    for header in headers:
        mapped = ALIASES.get(normalise_header(header))
        if mapped:
            field_by_header[header] = mapped
    detected = normalise_platform(platform) if platform else detect_platform(headers, filename)
    result = ImportResult(platform=detected)
    if "campaign" not in field_by_header.values():
        result.errors.append(
            "no campaign column found (looked for Campaign / Campaign name); "
            f"headers were: {', '.join(headers)}")
        return result

    for line_no, row in enumerate(reader, start=2):
        result.rows_seen += 1
        values: dict[str, object] = {}
        for header, field_name in field_by_header.items():
            # Link clicks beat all-clicks when both columns exist.
            if field_name == "clicks" and "link_clicks" in values:
                continue
            values[field_name] = row.get(header)
        campaign = str(values.get("campaign") or "").strip()
        if not campaign or campaign.lower() in ("total", "totals", "--"):
            result.rows_skipped += 1
            continue
        spend = parse_number(values.get("spend"))
        if spend is None:
            result.errors.append(f"line {line_no}: missing/invalid spend for '{campaign}'")
            continue
        if spend < 0:
            result.errors.append(f"line {line_no}: negative spend for '{campaign}'")
            continue
        revenue = parse_number(values.get("revenue"))
        roas = parse_number(values.get("roas"))
        if revenue is None and roas is not None:
            revenue = spend * roas
        clicks_raw = values.get("link_clicks", values.get("clicks"))
        record = CampaignRecord(
            platform=normalise_platform(str(values.get("platform") or detected)),
            campaign=campaign,
            spend=spend,
            impressions=int(parse_number(values.get("impressions")) or 0),
            clicks=int(parse_number(clicks_raw) or 0),
            conversions=parse_number(values.get("conversions")) or 0.0,
            revenue=revenue or 0.0,
            date=parse_date(values.get("date")),
            reach=(int(v) if (v := parse_number(values.get("reach"))) else None),
            frequency=parse_number(values.get("frequency")),
            daily_budget=parse_number(values.get("daily_budget")),
        )
        result.records.append(record)
    return result


def parse_csv_file(path: str | Path, platform: Optional[str] = None) -> ImportResult:
    path = Path(path)
    text = path.read_text(encoding="utf-8-sig", errors="replace")
    return parse_csv_text(text, platform=platform, filename=path.name)
