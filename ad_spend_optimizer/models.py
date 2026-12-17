"""Core data models: campaign records and user configuration."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Iterable, Optional


@dataclass
class CampaignRecord:
    """One row of ad performance: a campaign over a date or period.

    ``date`` is an ISO date string (YYYY-MM-DD) when the export had one, or
    ``None`` for period totals. ``reach``/``frequency``/``daily_budget`` are
    optional because not every platform exports them.
    """

    platform: str
    campaign: str
    spend: float = 0.0
    impressions: int = 0
    clicks: int = 0
    conversions: float = 0.0
    revenue: float = 0.0
    date: Optional[str] = None
    reach: Optional[int] = None
    frequency: Optional[float] = None
    daily_budget: Optional[float] = None

    def dedup_key(self) -> str:
        """Stable identity used to skip the same row on re-import."""
        parts = [
            self.platform.lower().strip(),
            self.campaign.lower().strip(),
            self.date or "",
            f"{self.spend:.2f}",
            str(self.impressions),
            str(self.clicks),
            f"{self.conversions:.2f}",
            f"{self.revenue:.2f}",
        ]
        return "|".join(parts)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "CampaignRecord":
        known = {f for f in cls.__dataclass_fields__}  # type: ignore[attr-defined]
        return cls(**{k: v for k, v in data.items() if k in known})


@dataclass
class Config:
    """Business assumptions that drive classification and profit maths.

    ``margin`` is gross margin as a fraction (0.40 = 40%). Break-even ROAS is
    ``1 / margin``: at 40% margin you need $2.50 of revenue per $1 of ad
    spend before the ads pay for themselves.
    """

    margin: float = 0.40
    target_roas: float = 3.0
    min_spend_for_decision: float = 50.0
    min_conversions_for_scale: float = 5.0
    min_test_budget: float = 20.0
    currency: str = "$"

    @property
    def break_even_roas(self) -> float:
        return 1.0 / self.margin if self.margin > 0 else float("inf")

    def validate(self) -> None:
        if not 0 < self.margin <= 1:
            raise ValueError("margin must be between 0 and 1 (e.g. 0.40 for 40%)")
        if self.target_roas <= 0:
            raise ValueError("target_roas must be positive")
        if self.min_spend_for_decision < 0 or self.min_test_budget < 0:
            raise ValueError("spend thresholds cannot be negative")

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Config":
        known = {f for f in cls.__dataclass_fields__}  # type: ignore[attr-defined]
        cfg = cls(**{k: v for k, v in (data or {}).items() if k in known})
        cfg.validate()
        return cfg


@dataclass
class CampaignSummary:
    """Aggregated totals for one (platform, campaign) across all its rows."""

    platform: str
    campaign: str
    spend: float = 0.0
    impressions: int = 0
    clicks: int = 0
    conversions: float = 0.0
    revenue: float = 0.0
    reach: Optional[int] = None
    frequency: Optional[float] = None
    daily_budget: Optional[float] = None
    row_count: int = 0
    dates: list[str] = field(default_factory=list)

    @property
    def label(self) -> str:
        return f"{self.campaign} ({self.platform})"


def aggregate(records: Iterable[CampaignRecord]) -> list[CampaignSummary]:
    """Group records by (platform, campaign), summing the countable fields.

    Reach is not additive across days (the same person can be reached twice),
    so we keep the maximum reach and derive frequency as impressions/reach
    when both are known; otherwise we keep the highest reported frequency.
    """
    groups: dict[tuple[str, str], CampaignSummary] = {}
    for rec in records:
        key = (rec.platform, rec.campaign)
        summary = groups.get(key)
        if summary is None:
            summary = CampaignSummary(platform=rec.platform, campaign=rec.campaign)
            groups[key] = summary
        summary.spend += rec.spend
        summary.impressions += rec.impressions
        summary.clicks += rec.clicks
        summary.conversions += rec.conversions
        summary.revenue += rec.revenue
        summary.row_count += 1
        if rec.date:
            summary.dates.append(rec.date)
        if rec.reach:
            summary.reach = max(summary.reach or 0, rec.reach)
        if rec.frequency is not None:
            summary.frequency = max(summary.frequency or 0.0, rec.frequency)
        if rec.daily_budget is not None:
            summary.daily_budget = rec.daily_budget
    result = list(groups.values())
    for summary in result:
        summary.dates.sort()
        if summary.reach:
            # Impressions / reach is the truest blended frequency.
            summary.frequency = summary.impressions / summary.reach
    result.sort(key=lambda s: s.spend, reverse=True)
    return result
