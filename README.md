# News Trend Alert Bot

A Python bot that pulls headlines from several RSS feeds, removes duplicate
stories, scores each headline for how likely it is to trend, and sends the top
ones to a Telegram chat.

## How it works

1. **Collect:** reads Google News, Google News (crypto search), CoinDesk and
   Cointelegraph RSS feeds. A feed that fails is reported and skipped.
2. **De-duplicate:** stores stories in SQLite. The same story is stored once,
   whether it repeats by URL or appears under a similar headline from another outlet.
3. **Score:** a weighted score from recency, source credibility, keyword matches,
   well-known names and "breaking/viral" wording.
4. **Alert:** sends the highest-scoring unsent stories to Telegram and marks them
   as sent, so running the bot again never repeats an alert.

## Setup

```
pip install -r requirements.txt
```

Create a bot with @BotFather on Telegram, then set two environment variables:

```
# macOS / Linux
export BOT_TOKEN=your-bot-token
export CHAT_ID=your-chat-id

# Windows
set BOT_TOKEN=your-bot-token
set CHAT_ID=your-chat-id
```

## Run

```
python news_bot.py
```

To run it on a schedule, use cron (macOS/Linux) or Task Scheduler (Windows).

## Settings

All settings are at the top of `news_bot.py`: the feed list, score threshold,
number of alerts per run, trusted sources, keywords and names.
