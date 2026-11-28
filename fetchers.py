"""Fetchers and parsers for all 5 news & calendar sources.

Sources:
1. Forex Factory (weekly economic calendar JSON with XML fallback + local cache)
2. Reuters (via Google News RSS constrained to site:reuters.com)
3. CoinDesk (official Arc RSS with Google News fallback)
4. Investing.com (Forex, Crypto, Economic Indicators RSS with fallback)
5. The Block (official RSS with Google News fallback)
"""

from __future__ import annotations

import logging
import re
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from typing import Any
from urllib.parse import urlparse, urlunparse

import requests
from bs4 import BeautifulSoup

from config import (
    FF_ALLOWED_IMPACTS,
    FF_CACHE_MINUTES,
    FOREX_FACTORY_CALENDAR_URL,
    FOREX_FACTORY_JSON_URL,
    FOREX_FACTORY_NEWS_FALLBACK_RSS,
    FOREX_FACTORY_NEWS_URL,
    FOREX_FACTORY_XML_URL,
    FOREX_KEYWORDS,
    HTTP_HEADERS,
    MAX_ARTICLE_AGE_HOURS,
    REQUEST_TIMEOUT_SECONDS,
    RSS_SOURCES,
    FeedSource,
)
from models import NewsItem, stable_id

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def clean_html_text(raw_html: str, max_len: int = 240) -> str:
    """Strip HTML tags, collapse whitespace, and truncate cleanly."""
    if not raw_html:
        return ""
    soup = BeautifulSoup(raw_html, "html.parser")
    text = soup.get_text(" ", strip=True)
    text = re.sub(r"\s+", " ", text).strip()
    if len(text) > max_len:
        cut = text[:max_len].rsplit(" ", 1)[0]
        return (cut or text[:max_len]).rstrip(".,;:") + "..."
    return text


def clean_title(title: str, strip_suffixes: tuple[str, ...] = ()) -> str:
    """Normalize whitespace and strip redundant publisher suffixes."""
    cleaned = re.sub(r"\s+", " ", (title or "")).strip()
    for suffix in strip_suffixes:
        if cleaned.endswith(suffix):
            cleaned = cleaned[: -len(suffix)].strip()
    return cleaned


def canonicalize_url(url: str) -> str:
    """Strip tracking query parameters for stable deduplication."""
    if not url:
        return ""
    parsed = urlparse(url.strip())
    # Keep query for Google News redirect links so each article stays unique
    if "news.google.com" in parsed.netloc.lower():
        return url.strip()
    return urlunparse((parsed.scheme, parsed.netloc, parsed.path.rstrip("/"), "", "", ""))


def parse_datetime_flexible(raw: str | None) -> datetime | None:
    """Parse RFC 2822, ISO-8601, or Forex Factory date strings into UTC."""
    if not raw:
        return None
    text = raw.strip()
    if not text:
        return None

    # 1. RFC 2822 (standard RSS pubDate)
    try:
        dt = parsedate_to_datetime(text)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except (TypeError, ValueError, IndexError):
        pass

    # 2. ISO-8601 (Atom updated/published, Forex Factory JSON)
    try:
        iso_text = text[:-1] + "+00:00" if text.endswith("Z") else text
        dt = datetime.fromisoformat(iso_text)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except ValueError:
        pass

    # 3. Common fallback formats
    for fmt in (
        "%Y-%m-%d %H:%M:%S",
        "%Y-%m-%d %H:%M",
        "%m-%d-%Y %I:%M%p",
        "%m-%d-%Y %H:%M",
    ):
        try:
            dt = datetime.strptime(text, fmt).replace(tzinfo=timezone.utc)
            return dt
        except ValueError:
            continue

    return None


def _local_tag(tag: str) -> str:
    """Return XML local tag name without namespace prefix."""
    return tag.rsplit("}", 1)[-1].lower() if "}" in tag else tag.lower()


def _child_text(elem: ET.Element, *names: str) -> str:
    """Return text of the first matching direct child tag (namespace-agnostic)."""
    targets = {n.lower() for n in names}
    for child in elem:
        if _local_tag(child.tag) in targets and child.text:
            text = child.text.strip()
            if text:
                return text
    return ""


def _child_link(elem: ET.Element) -> str:
    """Extract article URL from RSS <link> or Atom <link href='...'>."""
    for child in elem:
        if _local_tag(child.tag) == "link":
            href = (child.attrib.get("href") or "").strip()
            if href:
                return href
            if child.text and child.text.strip():
                return child.text.strip()
    return _child_text(elem, "guid", "id")


def matches_keywords(text: str, keywords: tuple[str, ...]) -> bool:
    """Return True if no keywords are required or any keyword matches on word boundaries."""
    if not keywords:
        return True
    haystack = (text or "").lower()
    for kw in keywords:
        pattern = r"\b" + re.escape(kw.lower()) + r"\b"
        if re.search(pattern, haystack):
            return True
    return False


# ---------------------------------------------------------------------------
# RSS / Atom Parser & Fetcher
# ---------------------------------------------------------------------------

def parse_rss_xml(xml_content: bytes | str, source: FeedSource, now: datetime | None = None) -> list[NewsItem]:
    """Parse RSS 2.0 or Atom XML bytes/str into a list of NewsItem objects."""
    now = now or datetime.now(timezone.utc)
    if isinstance(xml_content, str):
        xml_bytes = xml_content.encode("utf-8", errors="replace")
    else:
        xml_bytes = xml_content

    try:
        root = ET.fromstring(xml_bytes)
    except ET.ParseError as exc:
        logger.warning("[%s] XML parse failed: %s", source.name, exc)
        return []

    items: list[NewsItem] = []
    entries: list[ET.Element] = []

    for elem in root.iter():
        tag = _local_tag(elem.tag)
        if tag in ("item", "entry"):
            entries.append(elem)

    for entry in entries:
        raw_title = _child_text(entry, "title")
        title = clean_title(raw_title, source.strip_suffixes)
        link = _child_link(entry)
        if not title or not link:
            continue

        raw_date = _child_text(entry, "pubdate", "published", "updated", "date")
        published_at = parse_datetime_flexible(raw_date) or now

        raw_desc = _child_text(entry, "description", "summary", "encoded", "content")
        summary = clean_html_text(raw_desc)
        # Google News RSS descriptions often just repeat the title + publisher; drop redundant snippet
        if summary and summary.lower().startswith(title[:40].lower()):
            summary = ""

        if source.required_keywords and not matches_keywords(f"{title} {summary}", source.required_keywords):
            continue

        guid = _child_text(entry, "guid", "id")
        id_basis = canonicalize_url(link) or guid or title
        item_id = stable_id(source.name.lower(), id_basis)

        items.append(
            NewsItem(
                item_id=item_id,
                title=title,
                link=link,
                source=source.name,
                category=source.category,
                published_at=published_at,
                summary=summary,
            )
        )

    return items


def fetch_rss_source(
    source: FeedSource,
    session: requests.Session,
    now: datetime | None = None,
) -> list[NewsItem]:
    """Fetch an RSS source, automatically falling back to fallback_url on error."""
    now = now or datetime.now(timezone.utc)
    urls_to_try = [source.url] + ([source.fallback_url] if source.fallback_url else [])

    for idx, url in enumerate(urls_to_try):
        try:
            resp = session.get(url, headers=HTTP_HEADERS, timeout=REQUEST_TIMEOUT_SECONDS)
            resp.raise_for_status()
            parsed = parse_rss_xml(resp.content, source, now=now)
            if parsed:
                if idx > 0:
                    logger.info("[%s] Used fallback feed successfully (%d items)", source.name, len(parsed))
                return parsed
            logger.warning("[%s] Feed returned 0 items from %s", source.name, url)
        except requests.RequestException as exc:
            logger.warning("[%s] Failed fetching %s: %s", source.name, url, exc)

    return []


def fetch_all_rss_news(
    session: requests.Session | None = None,
    now: datetime | None = None,
    max_age_hours: int = MAX_ARTICLE_AGE_HOURS,
) -> list[NewsItem]:
    """Fetch news from Forex Factory News, Reuters, CoinDesk, Investing.com, and The Block."""
    now = now or datetime.now(timezone.utc)
    cutoff = now - timedelta(hours=max_age_hours)
    own_session = session is None
    sess = session or requests.Session()

    all_items: list[NewsItem] = []
    seen_ids: set[str] = set()
    seen_titles: set[str] = set()

    def _add_items(items: list[NewsItem]) -> int:
        kept = 0
        for item in items:
            if item.published_at < cutoff:
                continue
            if item.item_id in seen_ids or item.title_key in seen_titles:
                continue
            seen_ids.add(item.item_id)
            seen_titles.add(item.title_key)
            all_items.append(item)
            kept += 1
        return kept

    try:
        # 1. Forex Factory News (HTML page with Google News RSS fallback)
        ff_news = fetch_forex_factory_news(sess, now=now)
        kept_ff = _add_items(ff_news)
        logger.info("[Forex Factory - news] Fetched %d fresh items", kept_ff)

        # 2. RSS sources (Reuters, CoinDesk, Investing.com, The Block)
        for source in RSS_SOURCES:
            fetched = fetch_rss_source(source, sess, now=now)
            kept = _add_items(fetched)
            logger.info("[%s - %s] Fetched %d fresh items", source.name, source.category, kept)
    finally:
        if own_session:
            sess.close()

    all_items.sort(key=lambda x: x.published_at, reverse=True)
    return all_items


# ---------------------------------------------------------------------------
# Forex Factory News HTML Parser & Fetcher (with Google News RSS Fallback)
# ---------------------------------------------------------------------------

def parse_relative_time(raw: str, now: datetime) -> datetime | None:
    """Parse relative timestamps like '15 min ago', '3 hr ago', '1 day ago', 'just now'."""
    text = re.sub(r"\s+", " ", (raw or "").strip().lower())
    if not text:
        return None
    if text in ("just now", "now", "< 1 min ago"):
        return now

    m = re.search(r"(\d+)\s*(sec|second|min|minute|hr|hour|day|wk|week)s?\s+ago", text)
    if m:
        amount = int(m.group(1))
        unit = m.group(2)
        if unit.startswith("sec"):
            return now - timedelta(seconds=amount)
        if unit.startswith("min"):
            return now - timedelta(minutes=amount)
        if unit.startswith("hr") or unit.startswith("hour"):
            return now - timedelta(hours=amount)
        if unit.startswith("day"):
            return now - timedelta(days=amount)
        if unit.startswith("wk") or unit.startswith("week"):
            return now - timedelta(weeks=amount)

    return parse_datetime_flexible(raw)


def parse_forex_factory_news_html(
    html_content: str,
    now: datetime | None = None,
) -> list[NewsItem]:
    """Parse breaking Forex news stories from https://www.forexfactory.com/news HTML."""
    now = now or datetime.now(timezone.utc)
    soup = BeautifulSoup(html_content or "", "html.parser")
    items: list[NewsItem] = []
    seen_urls: set[str] = set()

    for block in soup.select(".news-block__item"):
        title_link = block.select_one(".news-block__title a[href]")
        if not title_link:
            continue

        title = clean_title(title_link.get_text(" ", strip=True), (" - Forex Factory", " | Forex Factory"))
        href = str(title_link.get("href") or "").strip()
        if not title or not href:
            continue

        if href.startswith("/"):
            link = f"https://www.forexfactory.com{href}"
        elif href.startswith("http"):
            link = href
        else:
            continue

        canonical = canonicalize_url(link)
        if canonical in seen_urls:
            continue
        seen_urls.add(canonical)

        # Parse relative timestamp (e.g. "15 min ago", "3 hr ago")
        time_el = block.select_one(".news-block__details .nowrap")
        raw_time = time_el.get_text(" ", strip=True) if time_el else ""
        published_at = parse_relative_time(raw_time, now) or now

        preview_el = block.select_one(".news-block__preview")
        summary = clean_html_text(preview_el.get_text(" ", strip=True)) if preview_el else ""

        item_id = stable_id("forex factory news", canonical)
        items.append(
            NewsItem(
                item_id=item_id,
                title=title,
                link=link,
                source="Forex Factory",
                category="forex",
                published_at=published_at,
                summary=summary,
            )
        )

    return items


def fetch_forex_factory_news(
    session: requests.Session,
    now: datetime | None = None,
) -> list[NewsItem]:
    """Fetch Forex Factory News directly from HTML, falling back to Google News RSS if blocked."""
    now = now or datetime.now(timezone.utc)
    try:
        resp = session.get(FOREX_FACTORY_NEWS_URL, headers=HTTP_HEADERS, timeout=REQUEST_TIMEOUT_SECONDS)
        resp.raise_for_status()
        parsed = parse_forex_factory_news_html(resp.text, now=now)
        if parsed:
            return parsed
        logger.warning("[Forex Factory - news] Direct HTML returned 0 stories; trying RSS fallback...")
    except requests.RequestException as exc:
        logger.warning("[Forex Factory - news] Direct HTML failed (%s); trying RSS fallback...", exc)

    fallback_source = FeedSource(
        name="Forex Factory",
        category="forex",
        url=FOREX_FACTORY_NEWS_FALLBACK_RSS,
        strip_suffixes=(" - Forex Factory", " | Forex Factory"),
        required_keywords=FOREX_KEYWORDS,
    )
    return fetch_rss_source(fallback_source, session, now=now)


# ---------------------------------------------------------------------------
# Forex Factory Economic Calendar Parser & Fetcher
# ---------------------------------------------------------------------------

def parse_forex_factory_json(
    payload: list[dict[str, Any]],
    allowed_impacts: frozenset[str] = FF_ALLOWED_IMPACTS,
) -> list[NewsItem]:
    """Parse Forex Factory weekly calendar JSON records."""
    events: list[NewsItem] = []
    for row in payload:
        if not isinstance(row, dict):
            continue
        title = str(row.get("title") or "").strip()
        impact = str(row.get("impact") or "").strip()
        currency = str(row.get("country") or "").strip().upper()
        date_str = str(row.get("date") or "").strip()

        if not title or not date_str:
            continue
        if allowed_impacts and impact.lower() not in allowed_impacts:
            continue

        event_dt = parse_datetime_flexible(date_str)
        if event_dt is None:
            continue

        forecast = str(row.get("forecast") or "").strip()
        previous = str(row.get("previous") or "").strip()
        item_id = stable_id("ff", currency, title.lower(), event_dt.isoformat())

        events.append(
            NewsItem(
                item_id=item_id,
                title=title,
                link=FOREX_FACTORY_CALENDAR_URL,
                source="Forex Factory",
                category="calendar",
                published_at=event_dt,
                impact=impact,
                currency=currency,
                forecast=forecast,
                previous=previous,
            )
        )

    events.sort(key=lambda x: x.published_at)
    return events


def parse_forex_factory_xml(
    xml_content: bytes | str,
    allowed_impacts: frozenset[str] = FF_ALLOWED_IMPACTS,
) -> list[NewsItem]:
    """Fallback parser for Forex Factory XML calendar format."""
    if isinstance(xml_content, str):
        xml_bytes = xml_content.encode("utf-8", errors="replace")
    else:
        xml_bytes = xml_content

    try:
        root = ET.fromstring(xml_bytes)
    except ET.ParseError as exc:
        logger.warning("[Forex Factory] XML parse failed: %s", exc)
        return []

    events: list[NewsItem] = []
    for elem in root.iter():
        if _local_tag(elem.tag) != "event":
            continue
        title = _child_text(elem, "title")
        currency = _child_text(elem, "country").upper()
        impact = _child_text(elem, "impact")
        date_part = _child_text(elem, "date")
        time_part = _child_text(elem, "time")
        forecast = _child_text(elem, "forecast")
        previous = _child_text(elem, "previous")
        url = _child_text(elem, "url") or FOREX_FACTORY_CALENDAR_URL

        if not title or not date_part:
            continue
        if allowed_impacts and impact.lower() not in allowed_impacts:
            continue

        combined = f"{date_part} {time_part}".strip() if time_part else date_part
        # Forex Factory XML dates are MM-DD-YYYY with 12h UTC times like 8:30am
        event_dt = parse_datetime_flexible(combined)
        if event_dt is None:
            # Handle all-day or tentative events gracefully
            try:
                event_dt = datetime.strptime(date_part, "%m-%d-%Y").replace(tzinfo=timezone.utc)
            except ValueError:
                continue

        item_id = stable_id("ff", currency, title.lower(), event_dt.isoformat())
        events.append(
            NewsItem(
                item_id=item_id,
                title=title,
                link=url,
                source="Forex Factory",
                category="calendar",
                published_at=event_dt,
                impact=impact,
                currency=currency,
                forecast=forecast,
                previous=previous,
            )
        )

    events.sort(key=lambda x: x.published_at)
    return events


def fetch_forex_factory_events(
    session: requests.Session | None = None,
    cache: dict[str, Any] | None = None,
    now: datetime | None = None,
    allowed_impacts: frozenset[str] = FF_ALLOWED_IMPACTS,
) -> tuple[list[NewsItem], dict[str, Any]]:
    """Fetch Forex Factory calendar events with 60-min caching to respect rate limits.

    Returns (events, updated_cache_dict).
    """
    now = now or datetime.now(timezone.utc)
    cache = cache or {}

    # Check cache freshness
    cached_at_str = cache.get("fetched_at")
    cached_events_raw = cache.get("events")
    if cached_at_str and isinstance(cached_events_raw, list):
        cached_at = parse_datetime_flexible(cached_at_str)
        if cached_at and (now - cached_at) < timedelta(minutes=FF_CACHE_MINUTES):
            logger.info("[Forex Factory] Using cached calendar (%d events)", len(cached_events_raw))
            restored = [
                NewsItem.from_dict(e)
                for e in cached_events_raw
                if not allowed_impacts or str(e.get("impact", "")).lower() in allowed_impacts
            ]
            restored.sort(key=lambda x: x.published_at)
            return restored, cache

    own_session = session is None
    sess = session or requests.Session()
    events: list[NewsItem] = []

    try:
        # 1. Try JSON feed first (includes explicit timezone offsets)
        try:
            resp = sess.get(FOREX_FACTORY_JSON_URL, headers=HTTP_HEADERS, timeout=REQUEST_TIMEOUT_SECONDS)
            resp.raise_for_status()
            data = resp.json()
            if isinstance(data, list):
                events = parse_forex_factory_json(data, allowed_impacts=allowed_impacts)
                logger.info("[Forex Factory] Fetched %d events from JSON feed", len(events))
        except (requests.RequestException, ValueError) as exc:
            logger.warning("[Forex Factory] JSON feed failed (%s), trying XML fallback...", exc)

        # 2. Fallback to XML feed if JSON failed or returned empty
        if not events:
            try:
                resp = sess.get(FOREX_FACTORY_XML_URL, headers=HTTP_HEADERS, timeout=REQUEST_TIMEOUT_SECONDS)
                resp.raise_for_status()
                events = parse_forex_factory_xml(resp.content, allowed_impacts=allowed_impacts)
                logger.info("[Forex Factory] Fetched %d events from XML feed", len(events))
            except requests.RequestException as exc:
                logger.warning("[Forex Factory] XML fallback also failed: %s", exc)
    finally:
        if own_session:
            sess.close()

    if events:
        new_cache = {
            "fetched_at": now.isoformat(),
            "events": [e.to_dict() for e in events],
        }
        return events, new_cache

    # If both network calls failed (e.g. temporary rate limit), reuse stale cache if present
    if isinstance(cached_events_raw, list) and cached_events_raw:
        logger.warning("[Forex Factory] Falling back to stale cached calendar")
        restored = [NewsItem.from_dict(e) for e in cached_events_raw]
        return restored, cache

    return [], cache
