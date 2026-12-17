"""Local JSON store: records, config and period snapshots.

Writes are atomic (write temp file, then ``os.replace``) and the previous
good file is copied to ``store.json.bak`` first, so a crash mid-write can
never destroy your data. A corrupt main file falls back to the backup.
"""

from __future__ import annotations

import json
import os
import shutil
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from .metrics import totals_metrics
from .models import CampaignRecord, Config, aggregate

ENV_DATA_DIR = "AD_SPEND_OPTIMIZER_DATA_DIR"
DEFAULT_DIR_NAME = ".ad-spend-optimizer"


def resolve_data_dir(explicit: Optional[str] = None) -> Path:
    if explicit:
        return Path(explicit).expanduser()
    env = os.environ.get(ENV_DATA_DIR)
    if env:
        return Path(env).expanduser()
    return Path.home() / DEFAULT_DIR_NAME


class Store:
    def __init__(self, data_dir: str | Path):
        self.data_dir = Path(data_dir)
        self.path = self.data_dir / "store.json"
        self.backup_path = self.data_dir / "store.json.bak"
        self.config = Config()
        self.records: list[CampaignRecord] = []
        self.snapshots: list[dict[str, Any]] = []
        self.load()

    # -- persistence --------------------------------------------------------
    def load(self) -> None:
        for candidate in (self.path, self.backup_path):
            if not candidate.exists():
                continue
            try:
                data = json.loads(candidate.read_text(encoding="utf-8"))
            except (json.JSONDecodeError, OSError):
                continue  # try the backup
            self.config = Config.from_dict(data.get("config") or {})
            self.records = [CampaignRecord.from_dict(r) for r in data.get("records", [])]
            self.snapshots = data.get("snapshots", [])
            return

    def save(self) -> None:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        payload = {
            "config": self.config.to_dict(),
            "records": [r.to_dict() for r in self.records],
            "snapshots": self.snapshots,
        }
        if self.path.exists():
            shutil.copyfile(self.path, self.backup_path)
        fd, tmp_name = tempfile.mkstemp(dir=self.data_dir, suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump(payload, handle, indent=2)
            os.replace(tmp_name, self.path)
        except BaseException:
            if os.path.exists(tmp_name):
                os.unlink(tmp_name)
            raise

    # -- records ------------------------------------------------------------
    def add_records(self, new_records: list[CampaignRecord]) -> tuple[int, int]:
        """Add records, skipping exact duplicates. Returns (added, duplicates)."""
        seen = {r.dedup_key() for r in self.records}
        added = duplicates = 0
        for record in new_records:
            if record.dedup_key() in seen:
                duplicates += 1
                continue
            seen.add(record.dedup_key())
            self.records.append(record)
            added += 1
        if added:
            self.save()
        return added, duplicates

    def reset(self) -> None:
        self.records = []
        self.snapshots = []
        self.save()

    # -- snapshots ----------------------------------------------------------
    def take_snapshot(self, label: Optional[str] = None) -> dict[str, Any]:
        summaries = aggregate(self.records)
        totals = totals_metrics(summaries, self.config)
        snapshot = {
            "id": len(self.snapshots) + 1,
            "label": label or f"snapshot-{len(self.snapshots) + 1}",
            "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "record_count": len(self.records),
            "campaign_count": len(summaries),
            "spend": totals.spend,
            "revenue": totals.revenue,
            "conversions": totals.conversions,
            "roas": totals.roas,
            "cpa": totals.cpa,
            "profit": totals.profit,
            "campaigns": [
                {"platform": s.platform, "campaign": s.campaign,
                 "spend": s.spend, "revenue": s.revenue,
                 "conversions": s.conversions}
                for s in summaries
            ],
        }
        self.snapshots.append(snapshot)
        self.save()
        return snapshot

    def find_snapshot(self, ref: str) -> Optional[dict[str, Any]]:
        for snapshot in self.snapshots:
            if str(snapshot["id"]) == ref or snapshot["label"] == ref:
                return snapshot
        return None


def compare_snapshots(older: dict[str, Any], newer: dict[str, Any]) -> dict[str, Any]:
    """Spend/ROAS/CPA/profit deltas between two snapshots."""
    def delta(key: str) -> dict[str, Optional[float]]:
        old, new = older.get(key), newer.get(key)
        if old is None or new is None:
            return {"old": old, "new": new, "change": None, "change_pct": None}
        return {
            "old": old, "new": new, "change": new - old,
            "change_pct": ((new - old) / old * 100.0) if old else None,
        }
    return {key: delta(key) for key in
            ("spend", "revenue", "conversions", "roas", "cpa", "profit")}
