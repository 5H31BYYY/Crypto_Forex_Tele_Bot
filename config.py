"""Configuration for the Crypto & Forex Telegram News Bot."""

from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import timedelta, timezone, tzinfo
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


@dataclass(frozen=True)
class FeedSource:
    """Definition of an RSS news feed with optional Google News fallback."""

    name: str
    category: str  # "crypto" or "forex"
    url: str
    fallback_url: str | None = None
    strip_suffixes: tuple[str, ...] = ()
    required_keywords: tuple[str, ...] = ()


CRYPTO_KEYWORDS: tuple[str, ...] = (
    "crypto", "cryptocurrency", "bitcoin", "btc", "ethereum", "eth",
    "solana", "sol", "xrp", "ripple", "tether", "usdt", "usdc",
    "stablecoin", "blockchain", "defi", "web3", "binance", "coinbase",
    "kraken", "token", "altcoin", "memecoin", "dogecoin", "nft",
    "digital asset", "crypto etf", "bitcoin etf", "ether etf", "miner",
    "mining", "halving", "wallet", "exchange", "on-chain",
)

FOREX_KEYWORDS: tuple[str, ...] = (
    "forex", "fx", "currency", "currencies", "exchange rate",
    "dollar", "usd", "greenback", "euro", "eur", "yen", "jpy",
    "pound", "sterling", "gbp", "yuan", "renminbi", "franc", "chf",
    "aussie", "aud", "loonie", "cad", "fed", "federal reserve",
    "fomc", "powell", "ecb", "lagarde", "boj", "bank of japan",
    "boe", "bank of england", "central bank", "interest rate",
    "rate cut", "rate hike", "inflation", "cpi", "ppi", "pce",
    "gdp", "payroll", "nonfarm", "unemployment", "jobs report",
    "treasury", "bond yield", "yields", "tariff", "trade deficit",
    "gold", "xau", "silver", "oil", "crude", "opec", "recession",
    "monetary policy", "economy", "economic", "markets", "market",
    "week ahead", "bank", "stocks", "equities", "bonds", "gilts",
)


# ---------------------------------------------------------------------------
# 5 News Sources: Forex Factory, Reuters, CoinDesk, Investing.com, The Block
# ---------------------------------------------------------------------------

FOREX_FACTORY_JSON_URL = "https://nfs.faireconomy.media/ff_calendar_thisweek.json"
FOREX_FACTORY_XML_URL = "https://nfs.faireconomy.media/ff_calendar_thisweek.xml"
FOREX_FACTORY_CALENDAR_URL = "https://www.forexfactory.com/calendar"
FOREX_FACTORY_NEWS_URL = "https://www.forexfactory.com/news"
FOREX_FACTORY_NEWS_FALLBACK_RSS = (
    "https://news.google.com/rss/search?"
    "q=site:forexfactory.com/news+when:1d&hl=en-US&gl=US&ceid=US:en"
)

RSS_SOURCES: tuple[FeedSource, ...] = (
    # 1. Reuters (via Google News RSS since Reuters discontinued native public RSS)
    FeedSource(
        name="Reuters",
        category="crypto",
        url=(
            "https://news.google.com/rss/search?"
            "q=site:reuters.com+(bitcoin+OR+crypto+OR+cryptocurrency+OR+ethereum+OR+stablecoin+OR+binance+OR+coinbase)+when:1d"
            "&hl=en-US&gl=US&ceid=US:en"
        ),
        strip_suffixes=(" - Reuters", " | Reuters"),
        required_keywords=CRYPTO_KEYWORDS,
    ),
    FeedSource(
        name="Reuters",
        category="forex",
        url=(
            "https://news.google.com/rss/search?"
            "q=site:reuters.com+(forex+OR+currencies+OR+dollar+OR+euro+OR+yen+OR+%22federal+reserve%22+OR+%22central+bank%22+OR+inflation+OR+%22interest+rate%22)+when:1d"
            "&hl=en-US&gl=US&ceid=US:en"
        ),
        strip_suffixes=(" - Reuters", " | Reuters"),
        required_keywords=FOREX_KEYWORDS,
    ),
    # 2. CoinDesk
    FeedSource(
        name="CoinDesk",
        category="crypto",
        url="https://www.coindesk.com/arc/outboundfeeds/rss/",
        fallback_url=(
            "https://news.google.com/rss/search?"
            "q=site:coindesk.com+when:1d&hl=en-US&gl=US&ceid=US:en"
        ),
        strip_suffixes=(" - CoinDesk", " | CoinDesk"),
    ),
    # 3. Investing.com (Forex, Crypto, and Economic Indicators)
    FeedSource(
        name="Investing.com",
        category="forex",
        url="https://www.investing.com/rss/news_1.rss",
        fallback_url=(
            "https://news.google.com/rss/search?"
            "q=site:investing.com+(forex+OR+currency+OR+dollar+OR+euro+OR+fed)+when:1d"
            "&hl=en-US&gl=US&ceid=US:en"
        ),
        strip_suffixes=(" - Investing.com", " | Investing.com"),
    ),
    FeedSource(
        name="Investing.com",
        category="crypto",
        url="https://www.investing.com/rss/news_301.rss",
        fallback_url=(
            "https://news.google.com/rss/search?"
            "q=site:investing.com+(crypto+OR+bitcoin+OR+ethereum)+when:1d"
            "&hl=en-US&gl=US&ceid=US:en"
        ),
        strip_suffixes=(" - Investing.com", " | Investing.com"),
    ),
    FeedSource(
        name="Investing.com",
        category="forex",
        url="https://www.investing.com/rss/news_95.rss",
        strip_suffixes=(" - Investing.com", " | Investing.com"),
    ),
    # 4. The Block
    FeedSource(
        name="The Block",
        category="crypto",
        url="https://www.theblock.co/rss.xml",
        fallback_url=(
            "https://news.google.com/rss/search?"
            "q=site:theblock.co+when:1d&hl=en-US&gl=US&ceid=US:en"
        ),
        strip_suffixes=(" - The Block", " | The Block"),
    ),
)


# ---------------------------------------------------------------------------
# Runtime settings (overridable via environment variables / GitHub Secrets)
# ---------------------------------------------------------------------------

def _int_env(name: str, default: int) -> int:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    try:
        return int(raw.strip())
    except ValueError:
        return default


def parse_timezone(tz_name: str) -> tuple[tzinfo, str]:
    """Parse an IANA timezone (e.g. 'Asia/Bangkok') or UTC offset ('UTC+7')."""
    cleaned = (tz_name or "UTC+7").strip()
    upper = cleaned.upper()
    if upper in ("UTC", "Z", "GMT"):
        return timezone.utc, "UTC"
    if upper.startswith("UTC+") or upper.startswith("UTC-"):
        sign = 1 if upper[3] == "+" else -1
        offset_part = upper[4:]
        if ":" in offset_part:
            h_str, m_str = offset_part.split(":", 1)
            hours, minutes = int(h_str), int(m_str)
        else:
            hours, minutes = int(offset_part), 0
        delta = timedelta(hours=sign * hours, minutes=sign * minutes)
        label = f"UTC{'+' if sign > 0 else '-'}{hours}" + (f":{minutes:02d}" if minutes else "")
        return timezone(delta), label
    try:
        tz = ZoneInfo(cleaned)
        return tz, cleaned
    except ZoneInfoNotFoundError:
        return timezone(timedelta(hours=7)), "UTC+7"


TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID", "").strip()

BOT_TIMEZONE_RAW = os.getenv("BOT_TIMEZONE", "UTC+7").strip() or "UTC+7"
BOT_TZ, BOT_TZ_LABEL = parse_timezone(BOT_TIMEZONE_RAW)

# Forex Factory filtering: High & Medium by default
FF_IMPACTS_RAW = os.getenv("FF_IMPACTS", "High,Medium")
FF_ALLOWED_IMPACTS: frozenset[str] = frozenset(
    part.strip().lower() for part in FF_IMPACTS_RAW.split(",") if part.strip()
)

# Alert window for Forex Factory economic events (minutes before/after event time)
FF_LOOKAHEAD_MINUTES = _int_env("FF_LOOKAHEAD_MINUTES", 30)
FF_LOOKBACK_MINUTES = _int_env("FF_LOOKBACK_MINUTES", 15)
FF_CACHE_MINUTES = _int_env("FF_CACHE_MINUTES", 60)

# News filtering & spam controls
MAX_ARTICLE_AGE_HOURS = _int_env("MAX_ARTICLE_AGE_HOURS", 24)
MAX_ALERTS_PER_RUN = _int_env("MAX_ALERTS_PER_RUN", 10)
INITIAL_RUN_MAX_ALERTS = _int_env("INITIAL_RUN_MAX_ALERTS", 5)
DIGEST_MAX_ITEMS_PER_CATEGORY = _int_env("DIGEST_MAX_ITEMS_PER_CATEGORY", 10)
SEEN_RETENTION_DAYS = _int_env("SEEN_RETENTION_DAYS", 7)

# HTTP & state settings
REQUEST_TIMEOUT_SECONDS = _int_env("REQUEST_TIMEOUT_SECONDS", 20)
STATE_FILE_PATH = os.getenv("STATE_FILE_PATH", "data/state.json")

HTTP_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/128.0.0.0 Safari/537.36"
    ),
    "Accept": "application/rss+xml, application/xml, application/json, text/xml;q=0.9, */*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
}
