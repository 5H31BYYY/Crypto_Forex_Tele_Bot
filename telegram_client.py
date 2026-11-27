"""Telegram Bot API client with rate-limit handling and dry-run support."""

from __future__ import annotations

import logging
import os
import time

import requests

from config import REQUEST_TIMEOUT_SECONDS

logger = logging.getLogger(__name__)


class TelegramClient:
    """Thin client for Telegram Bot API sendMessage."""

    def __init__(
        self,
        bot_token: str,
        chat_id: str,
        thread_id: str | None = None,
        dry_run: bool = False,
        session: requests.Session | None = None,
    ) -> None:
        self.bot_token = (bot_token or "").strip()
        self.chat_id = (chat_id or "").strip()
        self.thread_id = (thread_id or os.getenv("TELEGRAM_THREAD_ID", "")).strip()
        self.dry_run = dry_run
        self._own_session = session is None
        self.session = session or requests.Session()

        if not self.dry_run and (not self.bot_token or not self.chat_id):
            raise ValueError(
                "Missing TELEGRAM_BOT_TOKEN or TELEGRAM_CHAT_ID environment variable."
            )

    def close(self) -> None:
        if self._own_session:
            self.session.close()

    def send_html(
        self,
        text: str,
        disable_web_page_preview: bool = True,
        max_retries: int = 3,
    ) -> bool:
        """Send an HTML-formatted message to Telegram. Returns True on success."""
        if self.dry_run:
            print("=" * 60)
            print(text)
            print("=" * 60)
            return True

        url = f"https://api.telegram.org/bot{self.bot_token}/sendMessage"
        payload: dict[str, object] = {
            "chat_id": self.chat_id,
            "text": text,
            "parse_mode": "HTML",
            "disable_web_page_preview": disable_web_page_preview,
        }
        if self.thread_id:
            try:
                payload["message_thread_id"] = int(self.thread_id)
            except ValueError:
                logger.warning("Ignoring invalid TELEGRAM_THREAD_ID: %s", self.thread_id)

        for attempt in range(1, max_retries + 1):
            try:
                resp = self.session.post(url, json=payload, timeout=REQUEST_TIMEOUT_SECONDS)
                if resp.status_code == 200:
                    return True
                if resp.status_code == 429:
                    retry_after = 5
                    try:
                        data = resp.json()
                        retry_after = int(data.get("parameters", {}).get("retry_after", 5))
                    except ValueError:
                        pass
                    wait_sec = min(max(retry_after, 1), 30)
                    logger.warning("Telegram 429 rate limit; waiting %ds (attempt %d)", wait_sec, attempt)
                    time.sleep(wait_sec)
                    continue
                logger.error("Telegram API error %d: %s", resp.status_code, resp.text[:300])
                return False
            except requests.RequestException as exc:
                logger.warning("Telegram request failed (attempt %d/%d): %s", attempt, max_retries, exc)
                if attempt < max_retries:
                    time.sleep(2 * attempt)

        return False

    def send_many(self, messages: list[str], delay_seconds: float = 0.5) -> int:
        """Send a list of HTML messages with polite spacing. Returns count sent."""
        sent = 0
        for idx, msg in enumerate(messages):
            if self.send_html(msg):
                sent += 1
            if not self.dry_run and idx < len(messages) - 1 and delay_seconds > 0:
                time.sleep(delay_seconds)
        return sent
