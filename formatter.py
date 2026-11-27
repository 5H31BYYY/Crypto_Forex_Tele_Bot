"""Telegram HTML message formatters for breaking alerts and daily digests."""

from __future__ import annotations

import html
from datetime import datetime, timezone, tzinfo

from config import BOT_TZ, BOT_TZ_LABEL, DIGEST_MAX_ITEMS_PER_CATEGORY
from models import NewsItem

TELEGRAM_SAFE_MAX_LEN = 3900


def _esc(text: str) -> str:
    return html.escape(text or "", quote=True)


def _format_local_time(dt: datetime, tz: tzinfo, tz_label: str) -> str:
    local_dt = dt.astimezone(tz)
    return f"{local_dt.strftime('%d %b %Y, %H:%M')} ({tz_label})"


def _impact_badge(impact: str) -> str:
    low = (impact or "").strip().lower()
    if low == "high":
        return "🔴 HIGH IMPACT"
    if low == "medium":
        return "🟠 MEDIUM IMPACT"
    if low == "low":
        return "🟡 LOW IMPACT"
    return "⚪ ECONOMIC EVENT"


def _impact_dot(impact: str) -> str:
    low = (impact or "").strip().lower()
    if low == "high":
        return "🔴"
    if low == "medium":
        return "🟠"
    return "🟡"


def _relative_event_timing(event_dt: datetime, now: datetime) -> str:
    delta_min = int(round((event_dt - now).total_seconds() / 60))
    if delta_min > 1:
        return f"in {delta_min} min"
    if delta_min == 1:
        return "in 1 min"
    if delta_min >= -1:
        return "releasing now"
    return f"{abs(delta_min)} min ago"


def format_news_alert(
    item: NewsItem,
    tz: tzinfo = BOT_TZ,
    tz_label: str = BOT_TZ_LABEL,
) -> str:
    """Format a single breaking crypto or forex news article for Telegram HTML."""
    badge = "🪙 CRYPTO" if item.category == "crypto" else "💱 FOREX"
    lines = [
        f"{badge}  |  <b>{_esc(item.source)}</b>",
        "",
        f"<b>{_esc(item.title)}</b>",
    ]
    if item.summary:
        lines.extend(["", _esc(item.summary)])

    lines.extend(
        [
            "",
            f"🕒 {_esc(_format_local_time(item.published_at, tz, tz_label))}",
            f'🔗 <a href="{_esc(item.link)}">Read full article</a>',
        ]
    )
    return "\n".join(lines)


def format_calendar_alert(
    item: NewsItem,
    now: datetime | None = None,
    tz: tzinfo = BOT_TZ,
    tz_label: str = BOT_TZ_LABEL,
) -> str:
    """Format a single Forex Factory High/Medium impact economic event alert."""
    now = now or datetime.now(timezone.utc)
    timing = _relative_event_timing(item.published_at, now)
    badge = _impact_badge(item.impact)

    lines = [
        f"{badge}  |  <b>Forex Factory</b>",
        f"💱 Currency: <b>{_esc(item.currency or 'GLOBAL')}</b>",
        "",
        f"<b>{_esc(item.title)}</b>",
        "",
        f"⏰ {_esc(_format_local_time(item.published_at, tz, tz_label))} (<i>{_esc(timing)}</i>)",
    ]

    metrics: list[str] = []
    if item.forecast:
        metrics.append(f"Forecast: <code>{_esc(item.forecast)}</code>")
    if item.previous:
        metrics.append(f"Previous: <code>{_esc(item.previous)}</code>")
    if metrics:
        lines.append("📊 " + "  |  ".join(metrics))

    lines.append(f'🔗 <a href="{_esc(item.link)}">Open Forex Factory Calendar</a>')
    return "\n".join(lines)


def format_alert(
    item: NewsItem,
    now: datetime | None = None,
    tz: tzinfo = BOT_TZ,
    tz_label: str = BOT_TZ_LABEL,
) -> str:
    """Format any NewsItem (article or calendar event) for Telegram HTML."""
    if item.is_calendar_event:
        return format_calendar_alert(item, now=now, tz=tz, tz_label=tz_label)
    return format_news_alert(item, tz=tz, tz_label=tz_label)


def split_telegram_message(text: str, max_len: int = TELEGRAM_SAFE_MAX_LEN) -> list[str]:
    """Split a long Telegram HTML message cleanly along line boundaries."""
    if len(text) <= max_len:
        return [text]

    chunks: list[str] = []
    current_lines: list[str] = []
    current_len = 0

    for line in text.split("\n"):
        line_len = len(line) + 1
        if current_lines and current_len + line_len > max_len:
            chunks.append("\n".join(current_lines).strip())
            current_lines = [line]
            current_len = line_len
        else:
            current_lines.append(line)
            current_len += line_len

    if current_lines:
        chunks.append("\n".join(current_lines).strip())

    return [c for c in chunks if c]


def format_daily_digest(
    date_label: str,
    ff_events: list[NewsItem],
    news_items: list[NewsItem],
    tz: tzinfo = BOT_TZ,
    tz_label: str = BOT_TZ_LABEL,
    max_per_category: int = DIGEST_MAX_ITEMS_PER_CATEGORY,
) -> list[str]:
    """Build the Daily Crypto & Forex Digest as 1+ Telegram HTML message chunks."""
    crypto_news = [n for n in news_items if n.category == "crypto"]
    forex_news = [n for n in news_items if n.category == "forex"]

    lines: list[str] = [
        f"📊 <b>DAILY CRYPTO &amp; FOREX DIGEST</b>",
        f"🗓 {_esc(date_label)} ({_esc(tz_label)})",
        f"📌 Events today: <b>{len(ff_events)}</b>  |  Crypto: <b>{len(crypto_news)}</b>  |  Forex: <b>{len(forex_news)}</b>",
        "",
        "━━━━━━━━━━━━━━━━━━━━",
        "📅 <b>FOREX FACTORY — TODAY'S KEY EVENTS</b>",
    ]

    if ff_events:
        for ev in ff_events:
            t_str = ev.published_at.astimezone(tz).strftime("%H:%M")
            dot = _impact_dot(ev.impact)
            cur = _esc(ev.currency or "ALL")
            title = _esc(ev.title)
            meta_parts: list[str] = []
            if ev.forecast:
                meta_parts.append(f"F: {_esc(ev.forecast)}")
            if ev.previous:
                meta_parts.append(f"P: {_esc(ev.previous)}")
            meta = f" <i>({', '.join(meta_parts)})</i>" if meta_parts else ""
            lines.append(f"{dot} <code>{t_str}</code> <b>[{cur}]</b> {title}{meta}")
    else:
        lines.append("<i>No High or Medium impact economic events scheduled today.</i>")

    lines.extend(
        [
            "",
            "━━━━━━━━━━━━━━━━━━━━",
            "🪙 <b>TOP CRYPTO HEADLINES (LAST 24H)</b>",
        ]
    )

    if crypto_news:
        for idx, item in enumerate(crypto_news[:max_per_category], start=1):
            lines.append(
                f'{idx}. <a href="{_esc(item.link)}">{_esc(item.title)}</a> '
                f"<i>— {_esc(item.source)}</i>"
            )
    else:
        lines.append("<i>No crypto headlines collected in the last 24 hours.</i>")

    lines.extend(
        [
            "",
            "━━━━━━━━━━━━━━━━━━━━",
            "💱 <b>TOP FOREX &amp; MACRO HEADLINES (LAST 24H)</b>",
        ]
    )

    if forex_news:
        for idx, item in enumerate(forex_news[:max_per_category], start=1):
            lines.append(
                f'{idx}. <a href="{_esc(item.link)}">{_esc(item.title)}</a> '
                f"<i>— {_esc(item.source)}</i>"
            )
    else:
        lines.append("<i>No forex headlines collected in the last 24 hours.</i>")

    lines.extend(
        [
            "",
            "<i>Sources: Forex Factory, Reuters, CoinDesk, Investing.com, The Block</i>",
        ]
    )

    full_text = "\n".join(lines)
    return split_telegram_message(full_text)
