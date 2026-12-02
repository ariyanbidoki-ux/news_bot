"""US economic news -> Persian summary -> Telegram channel.

Reads RSS feeds, skips items already sent (seen_news.json), translates the
title and a short summary to Persian, and posts them to the channel.
"""
import calendar
import html
import json
import os
import re
import time

import feedparser
import requests

BOT_TOKEN = os.environ["TELEGRAM_BOT_TOKEN"]
CHANNEL = os.environ.get("TELEGRAM_CHANNEL", "@news_bazargan")

SEEN_FILE = "seen_news.json"
MAX_PER_RUN = 8          # max posts per run, so the channel is not flooded
FIRST_RUN_POSTS = 3      # on the very first run only the latest few are posted
SUMMARY_CHARS = 280
SEEN_LIMIT = 2000

HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; EconNewsBot/1.0)"}

# filter=False -> everything is posted (official sources, low volume)
# filter=True  -> only items containing one of the KEYWORDS
FEEDS = [
    {"name": "Federal Reserve", "fa": "فدرال رزرو",
     "url": "https://www.federalreserve.gov/feeds/press_all.xml", "filter": False},
    {"name": "BLS", "fa": "اداره آمار کار آمریکا",
     "url": "https://www.bls.gov/feed/bls_latest.rss", "filter": False},
    {"name": "CNBC Economy", "fa": "سی‌ان‌بی‌سی",
     "url": "https://www.cnbc.com/id/20910258/device/rss/rss.html", "filter": True},
    {"name": "MarketWatch", "fa": "مارکت‌واچ",
     "url": "https://feeds.content.dowjones.io/public/rss/mw_topstories", "filter": True},
    {"name": "Yahoo Finance", "fa": "یاهو فایننس",
     "url": "https://finance.yahoo.com/news/rssindex", "filter": True},
    # crypto: only important items, at most `cap` newest per run
    {"name": "Cointelegraph", "fa": "کوین‌تلگراف",
     "url": "https://cointelegraph.com/rss", "filter": "crypto", "cap": 2},
    {"name": "CoinDesk", "fa": "کوین‌دسک",
     "url": "https://www.coindesk.com/arc/outboundfeeds/rss/", "filter": "crypto", "cap": 2},
    {"name": "Decrypt", "fa": "دیکریپت",
     "url": "https://decrypt.co/feed", "filter": "crypto", "cap": 2},
    # Trump interviews: Google News search feed, title + source only (the feed has
    # no real summary). Title must contain both "Trump" and "interview".
    {"name": "Trump Interviews", "fa": "گوگل نیوز",
     "url": "https://news.google.com/rss/search?q=Trump+interview+when:1d&hl=en-US&gl=US&ceid=US:en",
     "filter": "interview", "cap": 2, "icon": "🎙", "tag": "#مصاحبه",
     "source_from_title": True, "no_summary": True},
]

INTERVIEW_RE = re.compile(
    r"(?=.*\btrump\b)(?=.*\binterview(?:s|ed)?\b)", re.IGNORECASE | re.DOTALL
)

# "important" crypto news: major coins/institutions + big events
CRYPTO_KEYWORDS = [
    "bitcoin", "btc", "ethereum", "ether", "xrp", "solana", "binance", "coinbase",
    "tether", "usdt", "stablecoin", "etf", "sec", "blackrock", "halving",
    "hack", "hacked", "exploit", "ban", "bans", "lawsuit", "regulation", "regulator",
    "approves", "approval", "all-time high", "record high", "crash", "plunge",
    "surge", "soars", "liquidation", "liquidations", "treasury", "reserve",
]
CRYPTO_RE = re.compile(
    r"\b(" + "|".join(re.escape(k) for k in CRYPTO_KEYWORDS) + r")\b", re.IGNORECASE
)

KEYWORDS = [
    "fed", "federal reserve", "powell", "fomc", "inflation", "cpi", "ppi", "pce",
    "jobs", "jobless", "unemployment", "payrolls", "gdp", "recession",
    "interest rate", "rate cut", "rate hike", "rates", "tariff", "tariffs",
    "treasury", "yields", "dollar", "economy", "economic", "sanctions",
    "oil", "gold", "bitcoin", "stocks", "wall street", "s&p 500", "nasdaq",
]
KEYWORD_RE = re.compile(
    r"\b(" + "|".join(re.escape(k) for k in KEYWORDS) + r")\b", re.IGNORECASE
)


def clean(text):
    text = re.sub(r"<[^>]+>", " ", text or "")
    text = html.unescape(text)
    return re.sub(r"\s+", " ", text).strip()


def shorten(text, limit=SUMMARY_CHARS):
    if len(text) <= limit:
        return text
    cut = text[:limit]
    # try to end at a sentence boundary
    idx = max(cut.rfind(". "), cut.rfind("! "), cut.rfind("? "))
    if idx > limit * 0.5:
        return cut[: idx + 1]
    return cut.rsplit(" ", 1)[0] + "…"


def translate(text):
    """English -> Persian with the free Google endpoint. Returns '' on failure."""
    if not text:
        return ""
    try:
        r = requests.get(
            "https://translate.googleapis.com/translate_a/single",
            params={"client": "gtx", "sl": "en", "tl": "fa", "dt": "t", "q": text},
            headers=HEADERS,
            timeout=20,
        )
        r.raise_for_status()
        return "".join(part[0] for part in r.json()[0] if part and part[0]).strip()
    except Exception as exc:
        print("translate failed:", exc)
        return ""


def load_seen():
    if not os.path.exists(SEEN_FILE):
        return [], True
    try:
        with open(SEEN_FILE, encoding="utf-8") as f:
            return json.load(f), False
    except Exception:
        return [], True


def save_seen(seen):
    with open(SEEN_FILE, "w", encoding="utf-8") as f:
        json.dump(seen[-SEEN_LIMIT:], f, ensure_ascii=False, indent=0)


def fetch(feed):
    r = requests.get(feed["url"], headers=HEADERS, timeout=30)
    r.raise_for_status()
    return feedparser.parse(r.content).entries


def entry_ts(entry):
    parsed = entry.get("published_parsed") or entry.get("updated_parsed")
    return calendar.timegm(parsed) if parsed else int(time.time())


def send(item):
    title_fa = translate(item["title"]) or item["title"]
    summary_fa = translate(item["summary"]) if item["summary"] else ""

    parts = [f"{item.get('icon', '📰')} <b>{html.escape(title_fa)}</b>"]
    if summary_fa:
        parts.append(html.escape(summary_fa))
    parts.append(
        f'🔗 <a href="{html.escape(item["link"], quote=True)}">منبع: {html.escape(item["fa"])}</a>'
    )
    if item.get("tag"):
        parts.append(item["tag"])
    parts.append(CHANNEL)
    text = "\n\n".join(parts)

    r = requests.post(
        f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage",
        json={
            "chat_id": CHANNEL,
            "text": text,
            "parse_mode": "HTML",
            "disable_web_page_preview": True,
        },
        timeout=30,
    )
    if not r.ok:
        print("telegram error:", r.status_code, r.text[:300])
    return r.ok


def main():
    seen, first_run = load_seen()
    seen_set = set(seen)
    new_items = []

    for feed in FEEDS:
        try:
            entries = fetch(feed)
        except Exception as exc:
            print(f"feed failed ({feed['name']}):", exc)
            continue

        patterns = {"crypto": CRYPTO_RE, "interview": INTERVIEW_RE}
        pattern = patterns.get(feed["filter"], KEYWORD_RE)
        feed_items = []
        for e in entries:
            link = e.get("link")
            title = clean(e.get("title", ""))
            if not link or not title or link in seen_set:
                continue

            source = feed["fa"]
            if feed.get("source_from_title") and " - " in title:
                # Google News titles look like "Headline - Outlet"
                title, source = title.rsplit(" - ", 1)
                title, source = title.strip(), source.strip() or feed["fa"]

            summary = "" if feed.get("no_summary") else clean(e.get("summary", ""))
            check_text = title if feed.get("no_summary") else f"{title} {summary}"
            if feed["filter"] and not pattern.search(check_text):
                seen.append(link)      # not relevant, never check again
                seen_set.add(link)
                continue

            if feed.get("source_from_title"):
                # same story from several outlets: skip if this headline was already seen
                tkey = "t:" + re.sub(r"\W+", " ", title.lower()).strip()[:60]
                if tkey in seen_set:
                    seen.append(link)
                    seen_set.add(link)
                    continue
                seen.append(tkey)
                seen_set.add(tkey)

            feed_items.append({
                "link": link,
                "title": title,
                "summary": shorten(summary),
                "fa": source,
                "icon": feed.get("icon", "📰"),
                "tag": feed.get("tag", ""),
                "ts": entry_ts(e),
            })

        cap = feed.get("cap")
        if cap and len(feed_items) > cap:
            feed_items.sort(key=lambda x: x["ts"])
            for old in feed_items[:-cap]:   # drop older extras, keep the newest few
                seen.append(old["link"])
                seen_set.add(old["link"])
            feed_items = feed_items[-cap:]
        new_items.extend(feed_items)

    new_items.sort(key=lambda x: x["ts"])

    if first_run:
        # do not dump the whole backlog: post the latest few, mark the rest as seen
        to_send = new_items[-FIRST_RUN_POSTS:]
        for item in new_items:
            if item not in to_send:
                seen.append(item["link"])
                seen_set.add(item["link"])
    else:
        to_send = new_items[:MAX_PER_RUN]

    sent = 0
    for item in to_send:
        if send(item):
            seen.append(item["link"])
            seen_set.add(item["link"])
            sent += 1
            time.sleep(3)   # stay under Telegram rate limits

    save_seen(seen)
    print(f"done: {sent} sent, {len(new_items) - len(to_send)} waiting for next run")


if __name__ == "__main__":
    main()
