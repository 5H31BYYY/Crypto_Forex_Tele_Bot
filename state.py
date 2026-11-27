"""Persistent state management stored in data/state.json (committed by GitHub Actions)."""

from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from config import SEEN_RETENTION_DAYS, STATE_FILE_PATH
from models import NewsItem

logger = logging.getLogger(__name__)


class BotState:
    """Tracks sent item IDs, title hashes, daily digest buffer, and Forex Factory cache."""

    def __init__(self, path: str | Path = STATE_FILE_PATH) -> None:
        self.path = Path(path)
        self.seen_ids: dict[str, str] = {}
        self.seen_titles: dict[str, str] = {}
        self.daily_items: list[dict[str, Any]] = []
        self.last_digest_date: str = ""
        self.ff_cache: dict[str, Any] = {}
        self.load()

    @property
    def is_first_run(self) -> bool:
        return len(self.seen_ids) == 0

    def load(self) -> None:
        if not self.path.exists():
            return
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                return
            self.seen_ids = dict(data.get("seen_ids") or {})
            self.seen_titles = dict(data.get("seen_titles") or {})
            raw_daily = data.get("daily_items")
            self.daily_items = list(raw_daily) if isinstance(raw_daily, list) else []
            self.last_digest_date = str(data.get("last_digest_date") or "")
            raw_ff = data.get("ff_cache")
            self.ff_cache = dict(raw_ff) if isinstance(raw_ff, dict) else {}
        except (OSError, json.JSONDecodeError) as exc:
            logger.warning("Could not load state from %s (%s); starting fresh", self.path, exc)

    def is_seen(self, item: NewsItem) -> bool:
        if item.item_id in self.seen_ids:
            return True
        if not item.is_calendar_event and item.title_key in self.seen_titles:
            return True
        return False

    def mark_seen(self, item: NewsItem, now: datetime | None = None) -> None:
        ts = (now or datetime.now(timezone.utc)).isoformat()
        self.seen_ids[item.item_id] = ts
        if not item.is_calendar_event:
            self.seen_titles[item.title_key] = ts

    def record_daily_item(self, item: NewsItem) -> None:
        """Add a news item to the rolling 24h daily digest buffer if not already present."""
        if item.is_calendar_event:
            return
        for existing in self.daily_items:
            if existing.get("item_id") == item.item_id:
                return
            if existing.get("title", "").strip().lower() == item.title.strip().lower():
                return
        self.daily_items.append(item.to_dict())

    def get_daily_news_items(self, now: datetime | None = None, hours: int = 24) -> list[NewsItem]:
        """Return buffered news items from the last `hours` hours."""
        now = now or datetime.now(timezone.utc)
        cutoff = now - timedelta(hours=hours)
        items: list[NewsItem] = []
        for raw in self.daily_items:
            item = NewsItem.from_dict(raw)
            if item.published_at >= cutoff:
                items.append(item)
        items.sort(key=lambda x: x.published_at, reverse=True)
        return items

    def prune(self, now: datetime | None = None, retention_days: int = SEEN_RETENTION_DAYS) -> None:
        """Remove expired seen IDs and old daily digest entries to keep state compact."""
        now = now or datetime.now(timezone.utc)
        seen_cutoff = now - timedelta(days=retention_days)
        daily_cutoff = now - timedelta(hours=30)

        def _keep_ts(ts_str: str) -> bool:
            try:
                dt = datetime.fromisoformat(ts_str)
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=timezone.utc)
                return dt >= seen_cutoff
            except ValueError:
                return False

        self.seen_ids = {k: v for k, v in self.seen_ids.items() if _keep_ts(v)}
        self.seen_titles = {k: v for k, v in self.seen_titles.items() if _keep_ts(v)}

        kept_daily: list[dict[str, Any]] = []
        for raw in self.daily_items:
            item = NewsItem.from_dict(raw)
            if item.published_at >= daily_cutoff:
                kept_daily.append(raw)
        # Keep most recent 200 items max
        kept_daily.sort(key=lambda d: d.get("published_at", ""), reverse=True)
        self.daily_items = kept_daily[:200]

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "seen_ids": self.seen_ids,
            "seen_titles": self.seen_titles,
            "daily_items": self.daily_items,
            "last_digest_date": self.last_digest_date,
            "ff_cache": self.ff_cache,
        }
        tmp_path = self.path.with_suffix(".tmp")
        tmp_path.write_text(
            json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        tmp_path.replace(self.path)
