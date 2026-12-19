"""
News Trend Alert Bot
Pulls headlines from several RSS feeds, removes duplicates (same URL or the
same story from different outlets), scores each headline for viral potential,
and sends the top ones to Telegram.

Setup:
    pip install requests python-dateutil
    set BOT_TOKEN and CHAT_ID as environment variables (never in the code)
Run:
    python news_bot.py
"""

import os, re, time, sqlite3, requests
from urllib.parse import urlparse
from xml.etree import ElementTree as ET
from dateutil import parser as dtparser

# ===== CONFIG =====
BOT_TOKEN = os.environ.get("BOT_TOKEN", "")
CHAT_ID = os.environ.get("CHAT_ID", "")

MIN_MEME_SCORE = 1
TOP_SEND = 5
ITEMS_PER_FEED = 20

# Each feed is (label, url). Add or remove feeds here.
FEEDS = [
    ("Google News", "https://news.google.com/rss?hl=en-US&gl=US&ceid=US:en"),
    ("Google News Crypto", "https://news.google.com/rss/search?q=crypto+OR+memecoin&hl=en-US&gl=US&ceid=US:en"),
    ("CoinDesk", "https://www.coindesk.com/arc/outboundfeeds/rss/"),
    ("Cointelegraph", "https://cointelegraph.com/rss"),
]

TIER1 = {"reuters.com", "apnews.com", "bbc.com", "bbc.co.uk", "bloomberg.com",
         "cnn.com", "x.com", "twitter.com", "coindesk.com", "cointelegraph.com"}

# All lowercase, because headlines are lowercased before matching
MEGA_MEME_KEYWORDS = [
    "viral", "crypto", "trending", "meme", "phenomenon", "hot topics", "ai", "coin",
    "arrested", "assassinated", "shot", "killed", "justice", "attack", "war", "president",
]
MEME_NAMES = ["trump", "elon", "putin", "biden", "maduro", "kim jong un", "zelensky", "cz"]
BUZZ_WORDS = ["trending", "viral", "breaking", "just in"]

DB = "meme_news.db"
HEADERS = {"User-Agent": "Mozilla/5.0 (news-trend-bot)"}


# ===== DB =====
def db():
    return sqlite3.connect(DB)


def init_db():
    c = db()
    c.execute("""
    CREATE TABLE IF NOT EXISTS news(
        url TEXT PRIMARY KEY,
        title TEXT,
        content TEXT,
        domain TEXT,
        ts INT,
        sent INT DEFAULT 0
    )""")
    # Columns added for multi-source support (also upgrades an older database)
    cols = {row[1] for row in c.execute("PRAGMA table_info(news)")}
    if "title_key" not in cols:
        c.execute("ALTER TABLE news ADD COLUMN title_key TEXT")
    if "feed" not in cols:
        c.execute("ALTER TABLE news ADD COLUMN feed TEXT")
    c.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_title_key ON news(title_key)")
    c.commit()
    c.close()


# ===== HELPERS =====
def domain(url):
    return urlparse(url).netloc.replace("www.", "")


def title_key(title):
    """Normalized headline used to spot the same story from different outlets.
    Google News adds ' - Outlet Name' to titles, so that suffix is dropped."""
    t = re.sub(r"\s+-\s+[^-]{2,60}$", "", title or "")
    return re.sub(r"[^a-z0-9]+", " ", t.lower()).strip()


def has_word(text, word):
    """Whole-word match, so 'ai' does not match 'said'."""
    return re.search(r"\b" + re.escape(word) + r"\b", text) is not None


def keyword_score(text):
    s = sum(25 for k in MEGA_MEME_KEYWORDS if has_word(text, k))
    return min(s, 40)


def name_score(text):
    return 20 if any(has_word(text, n) for n in MEME_NAMES) else 0


def social_boost(text):
    return 15 if any(has_word(text, w) for w in BUZZ_WORDS) else 0


def score(item):
    age_min = (time.time() - item["ts"]) / 60
    recency = max(0, 100 - age_min * 2)
    source = 100 if item["domain"] in TIER1 else 40
    text = item["text"]
    return round(
        0.45 * recency +
        0.25 * keyword_score(text) +
        0.2 * name_score(text) +
        0.1 * source +
        0.1 * social_boost(text), 1)


# ===== FEEDS =====
def fetch_feed(label, url):
    """Return parsed items from one RSS feed. A failing feed is reported and
    skipped, so one broken source never stops the others."""
    try:
        r = requests.get(url, headers=HEADERS, timeout=20)
        r.raise_for_status()
        root = ET.fromstring(r.content)
    except Exception as e:
        print(f"  ! {label}: {e}")
        return []

    items = []
    for it in root.findall(".//item")[:ITEMS_PER_FEED]:
        title = (it.findtext("title") or "").strip()
        link = (it.findtext("link") or "").strip()
        if not title or not link:
            continue
        desc = it.findtext("description") or ""
        try:
            ts = int(dtparser.parse(it.findtext("pubDate")).timestamp())
        except Exception:
            ts = int(time.time())
        # Google News links all point to news.google.com; the real outlet is in <source url=...>
        src = it.find("source")
        dom = domain(src.get("url")) if src is not None and src.get("url") else domain(link)
        items.append({"url": link, "title": title, "desc": desc,
                      "domain": dom, "ts": ts, "feed": label})
    print(f"  {label}: {len(items)} items")
    return items


def store(items):
    """Insert new items. Duplicates by URL or by normalized headline are ignored."""
    c = db()
    new = 0
    for i in items:
        cur = c.execute(
            "INSERT OR IGNORE INTO news(url,title,content,domain,ts,sent,title_key,feed) "
            "VALUES (?,?,?,?,?,0,?,?)",
            (i["url"], i["title"], i["desc"], i["domain"], i["ts"], title_key(i["title"]), i["feed"]))
        new += cur.rowcount
    c.commit()
    c.close()
    return new


# ===== TELEGRAM =====
def send(msg):
    r = requests.post(
        f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage",
        data={"chat_id": CHAT_ID, "text": msg, "parse_mode": "HTML",
              "disable_web_page_preview": True},
        timeout=20)
    return r.ok


def html_escape(s):
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


# ===== RUN ONCE =====
def run_once():
    if not BOT_TOKEN or not CHAT_ID:
        raise SystemExit("Set BOT_TOKEN and CHAT_ID environment variables first.")
    init_db()

    print("Fetching feeds...")
    items = []
    for label, url in FEEDS:
        items += fetch_feed(label, url)
    print(f"{store(items)} new stories after de-duplication")

    c = db()
    rows = c.execute(
        "SELECT url, title, content, domain, ts, feed FROM news "
        "WHERE sent=0 ORDER BY ts DESC LIMIT 50").fetchall()

    # Score every unsent story, then send the best ones first
    scored = []
    for url, title, content, dom, ts, feed in rows:
        item = {"url": url, "title": title, "domain": dom, "ts": ts,
                "text": f"{title} {content}".lower()}
        scored.append((score(item), item, feed))
    scored.sort(key=lambda x: -x[0])

    sent = 0
    for s, item, feed in scored:
        if sent >= TOP_SEND:
            break
        if s < MIN_MEME_SCORE:
            continue
        msg = (f"🚨 <b>MEME ALERT ({s}/120)</b>\n\n"
               f"<b>{html_escape(item['title'])}</b>\n"
               f"<i>{html_escape(item['domain'])} via {html_escape(feed or '')}</i>\n\n"
               f"🔗 <a href=\"{html_escape(item['url'])}\">Link</a>")
        if send(msg):
            c.execute("UPDATE news SET sent=1 WHERE url=?", (item["url"],))
            c.commit()
            sent += 1
    c.close()
    print(f"Done. Sent {sent} alert(s).")


if __name__ == "__main__":
    run_once()
