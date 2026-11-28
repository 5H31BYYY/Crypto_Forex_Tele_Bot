"""Unit tests for the Crypto & Forex Telegram News Bot."""

from __future__ import annotations

import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from bot import select_today_ff_events, select_upcoming_ff_events
from config import FeedSource, parse_timezone
from fetchers import (
    clean_html_text,
    parse_forex_factory_json,
    parse_forex_factory_news_html,
    parse_forex_factory_xml,
    parse_relative_time,
    parse_rss_xml,
)
from formatter import format_alert, format_daily_digest, split_telegram_message
from models import NewsItem
from state import BotState


SAMPLE_RSS = """<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0">
  <channel>
    <title>CoinDesk</title>
    <item>
      <title>Bitcoin Breaks $100K &amp; Sets Record - CoinDesk</title>
      <link>https://www.coindesk.com/markets/btc-100k?utm_source=rss</link>
      <pubDate>Fri, 27 Nov 2026 15:00:00 GMT</pubDate>
      <description>&lt;p&gt;Bitcoin surged past &lt;b&gt;$100,000&lt;/b&gt; amid strong ETF inflows.&lt;/p&gt;</description>
    </item>
  </channel>
</rss>
"""

SAMPLE_FF_JSON = [
    {
        "title": "Non-Farm Employment Change",
        "country": "USD",
        "date": "2026-11-27T13:30:00-05:00",
        "impact": "High",
        "forecast": "185K",
        "previous": "172K",
    },
    {
        "title": "Consumer Confidence",
        "country": "EUR",
        "date": "2026-11-27T14:00:00+00:00",
        "impact": "Medium",
        "forecast": "-12.5",
        "previous": "-13.1",
    },
    {
        "title": "Minor Bond Auction",
        "country": "USD",
        "date": "2026-11-27T15:00:00+00:00",
        "impact": "Low",
        "forecast": "",
        "previous": "",
    },
]

SAMPLE_FF_XML = """<?xml version="1.0" encoding="UTF-8"?>
<weeklyevents>
  <event>
    <title>CPI y/y</title>
    <country>USD</country>
    <date>11-27-2026</date>
    <time>1:30pm</time>
    <impact>High</impact>
    <forecast>2.6%</forecast>
    <previous>2.5%</previous>
  </event>
  <event>
    <title>Bank Holiday</title>
    <country>JPY</country>
    <date>11-27-2026</date>
    <time></time>
    <impact>Holiday</impact>
    <forecast></forecast>
    <previous></previous>
  </event>
</weeklyevents>
"""


class TestFetchersAndParsers(unittest.TestCase):
    def test_parse_rss_strips_suffix_and_html(self) -> None:
        source = FeedSource(
            name="CoinDesk",
            category="crypto",
            url="https://www.coindesk.com/arc/outboundfeeds/rss/",
            strip_suffixes=(" - CoinDesk",),
        )
        items = parse_rss_xml(SAMPLE_RSS, source)
        self.assertEqual(len(items), 1)
        item = items[0]
        self.assertEqual(item.title, "Bitcoin Breaks $100K & Sets Record")
        self.assertEqual(item.source, "CoinDesk")
        self.assertEqual(item.category, "crypto")
        self.assertIn("ETF inflows", item.summary)
        self.assertNotIn("<p>", item.summary)

    def test_parse_forex_factory_json_filters_high_and_medium(self) -> None:
        events = parse_forex_factory_json(SAMPLE_FF_JSON, allowed_impacts=frozenset({"high", "medium"}))
        self.assertEqual(len(events), 2)
        impacts = {ev.impact for ev in events}
        self.assertEqual(impacts, {"High", "Medium"})
        self.assertEqual(events[0].currency, "EUR")  # 14:00 UTC comes before 18:30 UTC (-05:00)
        self.assertEqual(events[1].currency, "USD")
        self.assertEqual(events[1].forecast, "185K")

    def test_parse_forex_factory_xml_fallback(self) -> None:
        events = parse_forex_factory_xml(SAMPLE_FF_XML, allowed_impacts=frozenset({"high", "medium"}))
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0].title, "CPI y/y")
        self.assertEqual(events[0].currency, "USD")

    def test_clean_html_truncates_cleanly(self) -> None:
        long_text = "<p>" + ("word " * 80) + "</p>"
        cleaned = clean_html_text(long_text, max_len=60)
        self.assertLessEqual(len(cleaned), 63)
        self.assertTrue(cleaned.endswith("..."))

    def test_required_keywords_filters_irrelevant_headlines(self) -> None:
        rss = """<?xml version="1.0" encoding="UTF-8"?>
        <rss version="2.0"><channel>
          <item>
            <title>Bitcoin rallies as spot ETF inflows accelerate - Reuters</title>
            <link>https://www.reuters.com/technology/btc-1</link>
            <pubDate>Fri, 27 Nov 2026 15:00:00 GMT</pubDate>
          </item>
          <item>
            <title>Austrian court hands ex-tycoon 6 months prison - Reuters</title>
            <link>https://www.reuters.com/world/benko-2</link>
            <pubDate>Fri, 27 Nov 2026 15:10:00 GMT</pubDate>
          </item>
        </channel></rss>"""
        source = FeedSource(
            name="Reuters",
            category="crypto",
            url="https://news.google.com/rss/search?q=test",
            strip_suffixes=(" - Reuters",),
            required_keywords=("bitcoin", "crypto", "ethereum"),
        )
        items = parse_rss_xml(rss, source)
        self.assertEqual(len(items), 1)
        self.assertIn("Bitcoin", items[0].title)

    def test_parse_forex_factory_news_html(self) -> None:
        html_doc = """
        <div class="news-block__item">
          <div class="news-block__title">
            <a href="/news/1439076-gold-outlook-can-xauusd-sustain-its-recent-rebound">
              Gold Outlook: Can XAU/USD Sustain Its Recent Rebound?
            </a>
          </div>
          <div class="news-block__body">
            <div class="news-block__content">
              <div class="news-block__details">
                <a href="/news/1439076/hit">From fxstreet.com</a>
                <em>|</em>
                <span class="nowrap">25 min ago</span>
              </div>
              <div class="news-block__preview">Gold prices held steady above key support levels.</div>
            </div>
          </div>
        </div>
        """
        now = datetime(2026, 11, 28, 12, 0, tzinfo=timezone.utc)
        items = parse_forex_factory_news_html(html_doc, now=now)
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0].source, "Forex Factory")
        self.assertEqual(items[0].category, "forex")
        self.assertEqual(
            items[0].link,
            "https://www.forexfactory.com/news/1439076-gold-outlook-can-xauusd-sustain-its-recent-rebound",
        )
        self.assertEqual(items[0].published_at, now - timedelta(minutes=25))
        self.assertIn("Gold prices held steady", items[0].summary)

    def test_parse_relative_time(self) -> None:
        now = datetime(2026, 11, 28, 12, 0, tzinfo=timezone.utc)
        self.assertEqual(parse_relative_time("3 hr ago", now), now - timedelta(hours=3))
        self.assertEqual(parse_relative_time("10 min ago", now), now - timedelta(minutes=10))
        self.assertEqual(parse_relative_time("just now", now), now)


class TestWindowAndState(unittest.TestCase):
    def test_upcoming_ff_window(self) -> None:
        now = datetime(2026, 11, 27, 13, 45, tzinfo=timezone.utc)
        events = parse_forex_factory_json(SAMPLE_FF_JSON, allowed_impacts=frozenset({"high", "medium"}))
        due = select_upcoming_ff_events(events, now, lookahead_minutes=30, lookback_minutes=15)
        self.assertEqual(len(due), 1)
        self.assertEqual(due[0].title, "Consumer Confidence")

    def test_today_ff_events(self) -> None:
        now = datetime(2026, 11, 27, 12, 0, tzinfo=timezone.utc)
        events = parse_forex_factory_json(SAMPLE_FF_JSON, allowed_impacts=frozenset({"high", "medium"}))
        today = select_today_ff_events(events, now)
        # In UTC+7, 14:00 UTC is 21:00 Nov 27 (today), 18:30 UTC is 01:30 Nov 28 (tomorrow)
        self.assertEqual(len(today), 1)
        self.assertEqual(today[0].title, "Consumer Confidence")

    def test_state_dedup_and_persistence(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            state_path = Path(tmpdir) / "state.json"
            state = BotState(state_path)
            self.assertTrue(state.is_first_run)

            now = datetime(2026, 11, 27, 15, 0, tzinfo=timezone.utc)
            item = NewsItem(
                item_id="abc123",
                title="Fed Signals Rate Pause",
                link="https://www.reuters.com/markets/fed",
                source="Reuters",
                category="forex",
                published_at=now,
            )
            self.assertFalse(state.is_seen(item))
            state.mark_seen(item, now=now)
            state.record_daily_item(item)
            state.save()

            reloaded = BotState(state_path)
            self.assertFalse(reloaded.is_first_run)
            self.assertTrue(reloaded.is_seen(item))
            # Duplicate title from another URL should also be deduped for news
            dup = NewsItem(
                item_id="different999",
                title="Fed Signals Rate Pause!",
                link="https://www.investing.com/news/fed",
                source="Investing.com",
                category="forex",
                published_at=now,
            )
            self.assertTrue(reloaded.is_seen(dup))
            self.assertEqual(len(reloaded.get_daily_news_items(now=now)), 1)

            # Pruning removes expired items
            future = now + timedelta(days=10)
            reloaded.prune(now=future, retention_days=7)
            self.assertEqual(len(reloaded.seen_ids), 0)


class TestFormatter(unittest.TestCase):
    def test_html_escaping_in_alerts(self) -> None:
        tz, label = parse_timezone("UTC+7")
        now = datetime(2026, 11, 27, 15, 0, tzinfo=timezone.utc)
        item = NewsItem(
            item_id="1",
            title="BTC > $100K & ETH < $5K",
            link="https://www.theblock.co/post/1?a=1&b=2",
            source="The Block",
            category="crypto",
            published_at=now,
            summary="Market moves <fast> & sharply.",
        )
        msg = format_alert(item, now=now, tz=tz, tz_label=label)
        self.assertIn("BTC &gt; $100K &amp; ETH &lt; $5K", msg)
        self.assertIn("&lt;fast&gt;", msg)
        self.assertIn("UTC+7", msg)

    def test_daily_digest_and_chunk_splitting(self) -> None:
        tz, label = parse_timezone("UTC+7")
        now = datetime(2026, 11, 27, 15, 0, tzinfo=timezone.utc)
        ff_events = parse_forex_factory_json(SAMPLE_FF_JSON, allowed_impacts=frozenset({"high", "medium"}))
        news = [
            NewsItem(
                item_id=f"c{i}",
                title=f"Crypto Headline Number {i}",
                link=f"https://www.coindesk.com/{i}",
                source="CoinDesk",
                category="crypto",
                published_at=now - timedelta(minutes=i),
            )
            for i in range(5)
        ] + [
            NewsItem(
                item_id=f"f{i}",
                title=f"Forex Headline Number {i}",
                link=f"https://www.reuters.com/{i}",
                source="Reuters",
                category="forex",
                published_at=now - timedelta(minutes=i),
            )
            for i in range(5)
        ]
        chunks = format_daily_digest(
            date_label="Friday, 27 Nov 2026",
            ff_events=ff_events,
            news_items=news,
            tz=tz,
            tz_label=label,
        )
        self.assertGreaterEqual(len(chunks), 1)
        combined = "\n".join(chunks)
        self.assertIn("DAILY CRYPTO &amp; FOREX DIGEST", combined)
        self.assertIn("Non-Farm Employment Change", combined)
        self.assertIn("Crypto Headline Number 0", combined)
        self.assertIn("Forex Headline Number 0", combined)

        # Verify splitter respects max_len
        big = "\n".join(f"Line {i}: " + ("x" * 100) for i in range(60))
        parts = split_telegram_message(big, max_len=1000)
        self.assertGreater(len(parts), 5)
        for p in parts:
            self.assertLessEqual(len(p), 1000)


if __name__ == "__main__":
    unittest.main()
