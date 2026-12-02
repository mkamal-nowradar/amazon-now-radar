#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Carrefour Egypt Deals Radar
Scans Carrefour Egypt (mafegy) promo + category pages with Playwright,
alerts a Telegram bot on products discounted >= MIN_DISCOUNT_PERCENT.
State is kept in sent_carrefour.json (committed back by the workflow).

Env:
  CARREFOUR_TELEGRAM_TOKEN  (required) bot token for the Carrefour bot
  CARREFOUR_CHAT_ID / NOW_CHAT_ID / CHAT_ID  comma-separated chat ids
  MIN_DISCOUNT_PERCENT      default 30
  MAX_RUN_SECONDS           default 900
  MAX_PAGES_PER_TARGET      default 3
"""

import os
import re
import json
import time
import urllib.parse
import requests
from playwright.sync_api import sync_playwright

TELEGRAM_TOKEN = (os.environ.get("CARREFOUR_TELEGRAM_TOKEN") or "").strip()
CHAT_ID = (
    os.environ.get("CARREFOUR_CHAT_ID")
    or os.environ.get("NOW_CHAT_ID")
    or os.environ.get("CHAT_ID")
    or ""
).strip()

HEADED = (os.environ.get("HEADED") or "").strip() == "1"
MIN_DISCOUNT = int((os.environ.get("MIN_DISCOUNT_PERCENT") or "30").strip())
MAX_RUN_SECONDS = int((os.environ.get("MAX_RUN_SECONDS") or "900").strip())
MAX_PAGES = int((os.environ.get("MAX_PAGES_PER_TARGET") or "3").strip())
REPEAT_DISCOUNT_JUMP = 5        # re-alert if discount grew by this many points
PRICE_DROP_ALERT = 0.15         # re-alert if price fell 15%+ since last alert
CACHE_TTL_DAYS = 7
STATE_FILE = "sent_carrefour.json"

BASE = "https://www.carrefouregypt.com"

TARGETS = [
    ("خصومات كبيرة", "/mafegy/ar/c/promo-big-discounts"),
    ("أفضل سعر", "/mafegy/ar/c/promo-best-price"),
    ("الأكثر طلبًا", "/mafegy/ar/c/promo-most-wanted"),
    ("ركن العروض", "/mafegy/ar/n/c/clp_promo-top-sellers"),
    ("السوبر ماركت", "/mafegy/ar/n/c/clp_cooking-ingredients"),
    ("الألبان", "/mafegy/ar/n/c/clp_milk-dairy"),
    ("المشروبات", "/mafegy/ar/n/c/clp_beverages-circular-icon"),
    ("سناكس", "/mafegy/ar/c/FEGY1740000"),
    ("الأطعمة المجمدة", "/mafegy/ar/n/c/clp_FEGY6000000"),
    ("مستلزمات الغسيل", "/mafegy/ar/n/c/clp_NFEGY3080000"),
    ("المناديل", "/mafegy/ar/n/c/clp_NFEGY3090000"),
    ("مستلزمات الأطفال", "/mafegy/ar/n/c/clp_FEGY1000000"),
]

START_TS = time.time()


def time_up():
    return (time.time() - START_TS) > MAX_RUN_SECONDS


def load_state():
    try:
        with open(STATE_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def save_state(state):
    cutoff = time.time() - CACHE_TTL_DAYS * 86400
    state = {k: v for k, v in state.items() if v.get("ts", 0) > cutoff}
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=1)


def tg_send(text):
    if not TELEGRAM_TOKEN or not CHAT_ID:
        print("Telegram env missing; would send:", text[:120])
        return False
    url = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendMessage"
    ok = True
    for cid in [c.strip() for c in CHAT_ID.split(",") if c.strip()]:
        try:
            r = requests.post(url, json={
                "chat_id": cid,
                "text": text,
                "parse_mode": "HTML",
                "disable_web_page_preview": False,
            }, timeout=15)
            if r.status_code != 200:
                ok = False
                print("Telegram error", r.status_code, r.text[:200])
        except Exception as e:
            ok = False
            print("Telegram exception", e)
    return ok


CARD_JS = r"""
() => {
  const seen = new Set();
  const out = [];
  for (const a of document.querySelectorAll('a[href*="/p/"]')) {
    const m = (a.getAttribute('href') || '').match(/\/p\/(\d+)/);
    if (!m || seen.has(m[1])) continue;
    seen.add(m[1]);
    let card = a;
    for (let i = 0; i < 10 && card.parentElement; i++) {
      card = card.parentElement;
      if (/OFF|EGP/.test(card.innerText) && card.innerText.length < 800) break;
    }
    const txt = card.innerText || '';
    const name = (a.innerText || '').trim();
    const off = (txt.match(/(\d+)%\s*OFF/) || [])[1];
    const nums = [...txt.matchAll(/(\d[\d,]*\.\d{2})/g)].map(x => parseFloat(x[1].replace(/,/g, '')));
    let price = null, old = null;
    if (nums.length >= 2 && off) { price = nums[0]; old = nums[1]; }
    else if (nums.length >= 1) { price = nums[0]; }
    let img = card.querySelector('img');
    out.push({
      id: m[1],
      name: name,
      href: a.getAttribute('href'),
      discount: off ? parseInt(off) : (old && price && old > price ? Math.round((1 - price / old) * 100) : 0),
      price: price,
      old: old,
      img: img ? (img.currentSrc || img.src || null) : null,
    });
  }
  return out;
}
"""


def esc(s):
    return (s or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def fmt(n):
    return f"{n:,.2f}".rstrip("0").rstrip(".")


class NavBlocked(Exception):
    pass


def scan(page, url):
    last_err = None
    for attempt in range(3):
        try:
            page.goto(url, wait_until="domcontentloaded", timeout=45000)
            break
        except Exception as e:
            last_err = e
            page.wait_for_timeout(4000 * (attempt + 1))
    else:
        raise NavBlocked(str(last_err))
    try:
        page.wait_for_selector('a[href*="/p/"]', timeout=20000)
    except Exception:
        pass
    page.wait_for_timeout(2500)
    # settle lazy content
    page.mouse.wheel(0, 1500)
    page.wait_for_timeout(1500)
    return page.evaluate(CARD_JS)


def main():
    state = load_state()
    scanned = 0
    new_alerts = 0
    top_discount = 0
    blocked = False
    nav_failures = 0
    sent_this_run = []

    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=not HEADED, args=[
            "--disable-blink-features=AutomationControlled", "--no-sandbox"])
        ctx = browser.new_context(
            locale="ar-EG",
            timezone_id="Africa/Cairo",
            viewport={"width": 1366, "height": 900},
            user_agent=("Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                        "AppleWebKit/537.36 (KHTML, like Gecko) "
                        "Chrome/131.0.0.0 Safari/537.36"),
        )
        ctx.add_init_script(
            "Object.defineProperty(navigator,'webdriver',{get:()=>undefined});"
        )
        page = ctx.new_page()

        for label, path in TARGETS:
            if time_up():
                print("time budget reached")
                break
            seen_first = None
            for pnum in range(MAX_PAGES):
                if time_up():
                    break
                sep = "&" if "?" in path else "?"
                url = f"{BASE}{path}" + (f"{sep}currentPage={pnum}" if pnum else "")
                try:
                    items = scan(page, url)
                except NavBlocked as e:
                    nav_failures += 1
                    print(f"navigation failed {url}: {e}")
                    break
                except Exception as e:
                    print(f"scan failed {url}: {e}")
                    break
                body_txt = ""
                try:
                    body_txt = page.inner_text("body")[:500]
                except Exception:
                    pass
                if re.search(r"Access Denied|blocked|unusual activity|captcha", body_txt, re.I):
                    blocked = True
                    print("anti-bot page detected at", url)
                    break
                if not items:
                    break
                if seen_first and items[0]["id"] == seen_first:
                    break  # same page again, no more pages
                seen_first = items[0]["id"]
                scanned += len(items)

                for it in items:
                    d = it["discount"]
                    if not d or d < MIN_DISCOUNT or not it["price"]:
                        continue
                    top_discount = max(top_discount, d)
                    pid = it["id"]
                    prev = state.get(pid)
                    alert = False
                    if not prev:
                        alert = True
                    elif d >= prev.get("discount", 0) + REPEAT_DISCOUNT_JUMP:
                        alert = True
                    elif it["price"] <= prev.get("price", 0) * (1 - PRICE_DROP_ALERT):
                        alert = True
                    state[pid] = {"discount": d, "price": it["price"], "ts": time.time()}
                    if not alert:
                        continue
                    link = urllib.parse.urljoin(BASE, it["href"].split("?")[0])
                    msg = (
                        f"🛒 <b>خصم {d}% في كارفور</b>\n"
                        f"{esc(it['name'])}\n"
                        f"💰 <b>{fmt(it['price'])} جنيه</b>"
                        + (f" بدل <s>{fmt(it['old'])}</s>" if it["old"] else "")
                        + f"\n🏷 {esc(label)}\n🔗 {link}"
                    )
                    if tg_send(msg):
                        new_alerts += 1
                        sent_this_run.append((d, it["name"]))
                        time.sleep(1)

        browser.close()

    save_state(state)

    if scanned == 0 and nav_failures:
        blocked = True
    if blocked:
        # Stay silent on Telegram when the site blocks this IP: nothing useful
        # for the user, and repeated blocked summaries are spam.
        print("BLOCKED: no page loaded, likely IP block. No Telegram summary sent.")
        print("nav_failures:", nav_failures, "run seconds:", int(time.time() - START_TS))
        return
    status = "سليمة ✅"
    summary = (
        f"🏁 انتهت جولة كارفور:\n"
        f"• المنتجات المفحوصة: {scanned}\n"
        f"• العروض المُرسلة: {new_alerts}\n"
        f"• أعلى خصم: {top_discount}%\n"
        f"• حالة الجلسة: {status}"
    )
    tg_send(summary)
    print(summary)
    print("run seconds:", int(time.time() - START_TS))


if __name__ == "__main__":
    main()
