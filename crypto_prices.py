"""Major crypto prices (USD) -> Telegram channel. Source: CoinGecko free API."""
import os
import time
from datetime import datetime
from zoneinfo import ZoneInfo

import requests

BOT_TOKEN = os.environ["TELEGRAM_BOT_TOKEN"]
CHANNEL = os.environ.get("TELEGRAM_CHANNEL", "@news_bazargan")

# (coingecko id, Persian name, symbol)
COINS = [
    ("bitcoin", "بیت‌کوین", "BTC"),
    ("ethereum", "اتریوم", "ETH"),
    ("binancecoin", "بایننس کوین", "BNB"),
    ("ripple", "ریپل", "XRP"),
    ("solana", "سولانا", "SOL"),
    ("the-open-network", "تون‌کوین", "TON"),
    ("dogecoin", "دوج‌کوین", "DOGE"),
]


def fmt_price(p):
    if p >= 100:
        return f"{p:,.0f}"
    if p >= 1:
        return f"{p:,.2f}"
    return f"{p:,.4f}"


def fmt_change(c):
    arrow = "🟢" if c >= 0 else "🔴"
    sign = "+" if c >= 0 else "-"
    return f"{arrow} {sign}{abs(c):.1f}٪"


def get_prices():
    ids = ",".join(c[0] for c in COINS)
    last_error = None
    for _ in range(3):
        try:
            r = requests.get(
                "https://api.coingecko.com/api/v3/simple/price",
                params={"ids": ids, "vs_currencies": "usd", "include_24hr_change": "true"},
                headers={"User-Agent": "Mozilla/5.0 (compatible; CryptoPriceBot/1.0)"},
                timeout=30,
            )
            r.raise_for_status()
            return r.json()
        except Exception as exc:
            last_error = exc
            time.sleep(5)
    raise RuntimeError(f"CoinGecko failed: {last_error}")


def build_message(data):
    now = datetime.now(ZoneInfo("Asia/Tehran")).strftime("%H:%M")
    lines = [f"₿ <b>قیمت ارزهای دیجیتال</b> (دلار) | ساعت {now}", ""]
    for cid, fa, sym in COINS:
        info = data.get(cid)
        if not info or "usd" not in info:
            continue
        change = info.get("usd_24h_change")
        line = f"{fa} ({sym}): <b>${fmt_price(info['usd'])}</b>"
        if change is not None:
            line += f"  {fmt_change(change)}"
        lines.append(line)
    lines += ["", "تغییر ۲۴ ساعته", CHANNEL]
    return "\n".join(lines)


def main():
    text = build_message(get_prices())
    r = requests.post(
        f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage",
        json={"chat_id": CHANNEL, "text": text, "parse_mode": "HTML",
              "disable_web_page_preview": True},
        timeout=30,
    )
    if not r.ok:
        raise SystemExit(f"telegram error: {r.status_code} {r.text[:300]}")
    print("sent")


if __name__ == "__main__":
    main()
