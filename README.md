# Crypto & Forex Telegram News Bot

Automated Telegram news alert bot for **Crypto** and **Forex**, powered by **GitHub Actions** with:
- **15-minute breaking alerts** (one message per new article/event, with spam cap & deduplication)
- **Daily Digest** (today's Forex Factory High & Medium impact economic calendar + top 24h Crypto & Forex headlines)
- **Zero server cost** — state is persisted in `data/state.json` and committed automatically by GitHub Actions.

---

## News Sources (5)

| # | Source | Category | Feed Type |
|---|---|---|---|
| 1 | **Forex Factory** | Breaking Forex News & Economic Calendar | Live News (`forexfactory.com/news` + RSS fallback) + weekly JSON calendar (XML fallback + 60-min cache) filtered to **High & Medium** impact |
| 2 | **Reuters** | Crypto & Forex | Google News RSS scoped to `site:reuters.com` (Crypto + Forex/Macro) |
| 3 | **CoinDesk** | Crypto | Official Arc RSS (with Google News fallback) |
| 4 | **Investing.com** | Forex, Crypto & Economy | Official RSS (`news_1.rss`, `news_301.rss`, `news_95.rss`) with fallback |
| 5 | **The Block** | Crypto | Official RSS (`rss.xml`) with Google News fallback |

---

## Project Structure

```text
.
├── .github/workflows/
│   ├── news-alert.yml      # Cron every 15 minutes (*/15 * * * *)
│   └── daily-digest.yml    # Daily summary at 00:00 UTC (07:00 AM UTC+7)
├── data/
│   └── state.json          # Persisted seen IDs, 24h digest buffer, FF cache
├── tests/
│   └── test_bot.py         # Unit tests
├── bot.py                  # Main CLI entry point (--mode alerts | digest)
├── config.py               # Feed definitions & environment configuration
├── fetchers.py             # RSS/Atom & Forex Factory parsers with fallbacks
├── formatter.py            # Telegram HTML message formatters
├── models.py               # Normalized NewsItem dataclass
├── state.py                # JSON state persistence & deduplication
├── telegram_client.py      # Telegram Bot API client with 429 retry
├── requirements.txt
└── .env.example
```

---

## Setup & Deployment (GitHub Actions)

### 1. Create Your Telegram Bot & Get Chat ID
1. Open Telegram, chat with **[@BotFather](https://t.me/BotFather)**, send `/newbot`, and copy your **`TELEGRAM_BOT_TOKEN`**.
2. Get your **`TELEGRAM_CHAT_ID`**:
   - **Personal chat:** Message your bot once, then open `https://api.telegram.org/bot<YOUR_TOKEN>/getUpdates` and copy `message.chat.id`.
   - **Channel / Group:** Add your bot as an Admin to the channel/group, send a message, and copy the negative ID (e.g., `-1001234567890`).

### 2. Push This Project to GitHub
```bash
git init
git add .
git commit -m "Initial commit: Crypto & Forex Telegram news bot"
git branch -M main
git remote add origin https://github.com/<YOUR_USERNAME>/<YOUR_REPO>.git
git push -u origin main
```

### 3. Add GitHub Repository Secrets
Go to your GitHub repo -> **Settings** -> **Secrets and variables** -> **Actions** -> **Secrets** -> **New repository secret**:

| Secret Name | Required | Description |
|---|---|---|
| `TELEGRAM_BOT_TOKEN` | Yes | Bot token from `@BotFather` |
| `TELEGRAM_CHAT_ID` | Yes | Target user, group, or channel ID |
| `TELEGRAM_THREAD_ID` | No | Topic ID if sending to a Telegram Forum Supergroup topic |

### 4. Enable Workflow Write Permissions
So GitHub Actions can commit updated `data/state.json` after each run:
- Go to **Settings** -> **Actions** -> **General** -> **Workflow permissions**
- Select **Read and write permissions** -> **Save**.

### 5. Test Manually in GitHub Actions
Go to the **Actions** tab -> select **Crypto & Forex News Alert (15m)** or **Daily Crypto & Forex Digest** -> click **Run workflow**.

---

## Optional Customization (GitHub Actions Variables)

Under **Settings -> Secrets and variables -> Actions -> Variables**, you can optionally customize:

| Variable | Default | Description |
|---|---|---|
| `BOT_TIMEZONE` | `UTC+7` | Display timezone (supports `UTC+7`, `UTC`, or IANA like `Asia/Phnom_Penh`, `Asia/Bangkok`, `America/New_York`) |
| `FF_IMPACTS` | `High,Medium` | Forex Factory impact levels to alert (`High` or `High,Medium` or `High,Medium,Low`) |
| `MAX_ALERTS_PER_RUN` | `10` | Max breaking alerts sent per 15-minute cycle |
| `DIGEST_MAX_ITEMS_PER_CATEGORY` | `10` | Max Crypto headlines & max Forex headlines in the Daily Digest |

To change the **Daily Digest time**, edit the `cron:` line in `.github/workflows/daily-digest.yml` (GitHub Actions cron uses **UTC**, so `0 0 * * *` = 07:00 AM UTC+7).

---

## Local Testing

```bash
pip install -r requirements.txt

# Run unit tests
python -m unittest discover -s tests -v

# Dry-run 15-minute alerts (prints messages to terminal without sending to Telegram)
python bot.py --mode alerts --dry-run

# Dry-run Daily Digest
python bot.py --mode digest --dry-run
```

To test sending real Telegram messages locally, copy `.env.example` to `.env`, fill in your token and chat ID, and run `python bot.py --mode alerts`.
