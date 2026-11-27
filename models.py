"""Data models for news items and Forex Factory economic calendar events."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any


def normalize_text_key(text: str) -> str:
    """Create a normalized alphanumeric key for title-level deduplication."""
    cleaned = re.sub(r"[^a-z0-9]+", " ", (text or "").lower()).strip()
    return hashlib.sha256(cleaned.encode("utf-8")).hexdigest()[:16]


def stable_id(*parts: str) -> str:
    """Create a deterministic short SHA-256 ID from string parts."""
    joined = "|".join(p.strip() for p in parts if p is not None)
    return hashlib.sha256(joined.encode("utf-8")).hexdigest()[:24]


@dataclass
class NewsItem:
    """Normalized representation of a news headline or economic calendar event."""

    item_id: str
    title: str
    link: str
    source: str
    category: str  # "crypto", "forex", or "calendar"
    published_at: datetime
    summary: str = ""
    # Forex Factory specific fields
    impact: str = ""      # "High", "Medium", "Low", "Holiday"
    currency: str = ""    # e.g. "USD", "EUR", "GBP"
    forecast: str = ""
    previous: str = ""
    title_key: str = field(init=False)

    def __post_init__(self) -> None:
        if self.published_at.tzinfo is None:
            self.published_at = self.published_at.replace(tzinfo=timezone.utc)
        else:
            self.published_at = self.published_at.astimezone(timezone.utc)
        self.title_key = normalize_text_key(self.title)

    @property
    def is_calendar_event(self) -> bool:
        return self.category == "calendar"

    def to_dict(self) -> dict[str, Any]:
        return {
            "item_id": self.item_id,
            "title": self.title,
            "link": self.link,
            "source": self.source,
            "category": self.category,
            "published_at": self.published_at.isoformat(),
            "summary": self.summary,
            "impact": self.impact,
            "currency": self.currency,
            "forecast": self.forecast,
            "previous": self.previous,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "NewsItem":
        raw_dt = data.get("published_at", "")
        try:
            dt = datetime.fromisoformat(raw_dt)
        except ValueError:
            dt = datetime.now(timezone.utc)
        return cls(
            item_id=str(data.get("item_id", "")),
            title=str(data.get("title", "")),
            link=str(data.get("link", "")),
            source=str(data.get("source", "")),
            category=str(data.get("category", "forex")),
            published_at=dt,
            summary=str(data.get("summary", "")),
            impact=str(data.get("impact", "")),
            currency=str(data.get("currency", "")),
            forecast=str(data.get("forecast", "")),
            previous=str(data.get("previous", "")),
        )
