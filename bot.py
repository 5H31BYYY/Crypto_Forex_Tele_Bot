"""Crypto & Forex Telegram News Bot entry point.

Runs on GitHub Actions every 15 minutes for breaking alerts (--mode alerts)
and once daily for a full summary digest (--mode digest).
"""

from __future__ import annotations

import argparse
import logging
import os
import sys
from datetime import datetime, timedelta, timezone

import requests
from dotenv import load_dotenv

# Load .env before importing config so local environment variables take effect
load_dotenv()

import config  # noqa: E402
from fetchers import fetch_all_rss_news, fetch_forex_factory_events  # noqa: E402
from formatter import format_alert, format_daily_digest  # noqa: E402
from models import NewsItem  # noqa: E402
from state import BotState  # noqa: E402
from telegram_client import TelegramClient  # noqa: E402

logger = logging.getLogger("crypto_forex_bot")


def select_upcoming_ff_events(
    events: list[NewsItem],
    now: datetime,
    lookahead_minutes: int = config.FF_LOOKAHEAD_MINUTES,
    lookback_minutes: int = config.FF_LOOKBACK_MINUTES,
) -> list[NewsItem]:
    """Filter Forex Factory events occurring within the alert window around `now`."""
    window_start = now - timedelta(minutes=lookback_minutes)
    window_end = now + timedelta(minutes=lookahead_minutes)
    return [ev for ev in events if window_start <= ev.published_at <= window_end]


def select_today_ff_events(events: list[NewsItem], now: datetime) -> list[NewsItem]:
    """Filter Forex Factory events scheduled for today's calendar date in BOT_TZ."""
    today_local = now.astimezone(config.BOT_TZ).date()
    today_events = [ev for ev in events if ev.published_at.astimezone(config.BOT_TZ).date() == today_local]
    today_events.sort(key=lambda x: x.published_at)
    return today_events


def run_alerts_mode(dry_run: bool = False) -> int:
    """Fetch all 5 sources and send individual alerts for new items & upcoming events."""
    now = datetime.now(timezone.utc)
    state = BotState(config.STATE_FILE_PATH)
    first_run = state.is_first_run

    session = requests.Session()
    tg = TelegramClient(
        bot_token=os.getenv("TELEGRAM_BOT_TOKEN", config.TELEGRAM_BOT_TOKEN),
        chat_id=os.getenv("TELEGRAM_CHAT_ID", config.TELEGRAM_CHAT_ID),
        dry_run=dry_run,
        session=session,
    )

    try:
        # 1. Fetch Forex Factory weekly calendar (cached for 60 min)
        ff_all, updated_cache = fetch_forex_factory_events(
            session=session,
            cache=state.ff_cache,
            now=now,
        )
        state.ff_cache = updated_cache
        ff_due = [
            ev
            for ev in select_upcoming_ff_events(ff_all, now)
            if not state.is_seen(ev)
        ]

        # 2. Fetch RSS news from Reuters, CoinDesk, Investing.com, The Block
        rss_all = fetch_all_rss_news(session=session, now=now)
        unseen_rss = [item for item in rss_all if not state.is_seen(item)]

        # Record all newly discovered articles for the Daily Digest
        for item in unseen_rss:
            state.record_daily_item(item)

        # 3. Apply spam cap (smaller cap on initial run to avoid flooding the chat)
        cap = config.INITIAL_RUN_MAX_ALERTS if first_run else config.MAX_ALERTS_PER_RUN

        # Prioritize upcoming High/Medium Forex Factory events, then newest news
        selected_ff = ff_due[:cap]
        remaining_slots = max(cap - len(selected_ff), 0)
        selected_news = unseen_rss[:remaining_slots]

        # Send in chronological order (oldest -> newest)
        to_send = sorted(selected_ff + selected_news, key=lambda x: x.published_at)

        logger.info(
            "Found %d upcoming Forex Factory events and %d unseen news items; sending %d (cap=%d, first_run=%s)",
            len(ff_due),
            len(unseen_rss),
            len(to_send),
            cap,
            first_run,
        )

        sent_count = 0
        for item in to_send:
            msg = format_alert(item, now=now, tz=config.BOT_TZ, tz_label=config.BOT_TZ_LABEL)
            if tg.send_html(msg):
                sent_count += 1
                state.mark_seen(item, now=now)

        # On first run, mark the remaining older backlog as seen so the next 15-min run
        # only alerts genuinely new articles instead of dumping old headlines.
        if first_run and (sent_count > 0 or not to_send):
            for item in unseen_rss[remaining_slots:]:
                state.mark_seen(item, now=now)
            logger.info("Initial run seeded %d older items in state to prevent backlog flood", len(unseen_rss[remaining_slots:]))

        state.prune(now=now)
        if not dry_run:
            state.save()

        logger.info("Alerts run complete: %d message(s) delivered.", sent_count)
        return 0
    finally:
        tg.close()
        session.close()


def run_digest_mode(dry_run: bool = False, force: bool = False) -> int:
    """Build and send the Daily Crypto & Forex Digest."""
    now = datetime.now(timezone.utc)
    local_now = now.astimezone(config.BOT_TZ)
    today_str = local_now.strftime("%Y-%m-%d")
    date_label = local_now.strftime("%A, %d %b %Y")

    state = BotState(config.STATE_FILE_PATH)
    if not force and not dry_run and state.last_digest_date == today_str:
        logger.info("Daily digest already sent for %s; skipping (use --force-digest to override).", today_str)
        return 0

    session = requests.Session()
    tg = TelegramClient(
        bot_token=os.getenv("TELEGRAM_BOT_TOKEN", config.TELEGRAM_BOT_TOKEN),
        chat_id=os.getenv("TELEGRAM_CHAT_ID", config.TELEGRAM_CHAT_ID),
        dry_run=dry_run,
        session=session,
    )

    try:
        # Fetch fresh Forex Factory events + RSS news so the digest is complete even on day 1
        ff_all, updated_cache = fetch_forex_factory_events(
            session=session,
            cache=state.ff_cache,
            now=now,
        )
        state.ff_cache = updated_cache
        today_ff = select_today_ff_events(ff_all, now)

        fresh_rss = fetch_all_rss_news(session=session, now=now)
        for item in fresh_rss:
            state.record_daily_item(item)

        digest_news = state.get_daily_news_items(now=now, hours=24)

        chunks = format_daily_digest(
            date_label=date_label,
            ff_events=today_ff,
            news_items=digest_news,
            tz=config.BOT_TZ,
            tz_label=config.BOT_TZ_LABEL,
            max_per_category=config.DIGEST_MAX_ITEMS_PER_CATEGORY,
        )

        sent = tg.send_many(chunks)
        if sent == len(chunks) and not dry_run:
            state.last_digest_date = today_str
            state.prune(now=now)
            state.save()
            logger.info("Daily digest sent (%d message chunk(s)) for %s.", sent, today_str)
        elif dry_run:
            logger.info("Dry-run daily digest produced %d message chunk(s).", len(chunks))
        else:
            logger.error("Daily digest partially failed (%d/%d chunks sent).", sent, len(chunks))
            return 1

        return 0
    finally:
        tg.close()
        session.close()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Crypto & Forex Telegram News Bot")
    parser.add_argument(
        "--mode",
        choices=("alerts", "digest"),
        default="alerts",
        help="Run mode: 'alerts' (15-min breaking alerts) or 'digest' (daily summary).",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Fetch live feeds and print formatted Telegram messages without sending or saving state.",
    )
    parser.add_argument(
        "--force-digest",
        action="store_true",
        help="Send the daily digest even if one was already recorded for today.",
    )
    parser.add_argument(
        "--verbose",
        action="store_true",
        help="Enable verbose debug logging.",
    )
    args = parser.parse_args(argv)

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )

    if args.mode == "digest":
        return run_digest_mode(dry_run=args.dry_run, force=args.force_digest)
    return run_alerts_mode(dry_run=args.dry_run)


if __name__ == "__main__":
    sys.exit(main())
