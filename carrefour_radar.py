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
import sys
import glob
import re
import json
import time
import urllib.parse
import requests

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

# Priority sections (scanned first, alerts tagged with a star):
# cheese, dairy/milk, food in general, Nescafe, chocolate.
# The other sections are still scanned after these.
PRIORITY_TARGETS = [
    ("جبنة", "/mafegy/ar/search?keyword=%D8%AC%D8%A8%D9%86%D8%A9"),
    ("الألبان", "/mafegy/ar/n/c/clp_milk-dairy"),
    ("لبن", "/mafegy/ar/search?keyword=%D9%84%D8%A8%D9%86"),
    ("نسكافيه", "/mafegy/ar/search?keyword=%D9%86%D8%B3%D9%83%D8%A7%D9%81%D9%8A%D9%87"),
    ("شوكولاتة", "/mafegy/ar/search?keyword=%D8%B4%D9%88%D9%83%D9%88%D9%84%D8%A7%D8%AA%D8%A9"),
    ("السوبر ماركت (أطعمة)", "/mafegy/ar/n/c/clp_cooking-ingredients"),
    ("الأطعمة المجمدة", "/mafegy/ar/n/c/clp_FEGY6000000"),
]
PRIORITY_LABELS = {l for l, _ in PRIORITY_TARGETS}

REGULAR_TARGETS = [
    ("خصومات كبيرة", "/mafegy/ar/c/promo-big-discounts"),
    ("أفضل سعر", "/mafegy/ar/c/promo-best-price"),
    ("الأكثر طلبًا", "/mafegy/ar/c/promo-most-wanted"),
    ("ركن العروض", "/mafegy/ar/n/c/clp_promo-top-sellers"),
    ("المشروبات", "/mafegy/ar/n/c/clp_beverages-circular-icon"),
    ("سناكس", "/mafegy/ar/c/FEGY1740000"),
    ("مستلزمات الغسيل", "/mafegy/ar/n/c/clp_NFEGY3080000"),
    ("المناديل", "/mafegy/ar/n/c/clp_NFEGY3090000"),
    ("مستلزمات الأطفال", "/mafegy/ar/n/c/clp_FEGY1000000"),
]

# Full catalog: every top-level department, paged until it runs out.
# Each run resumes where the previous one stopped (cursor stored in the
# state file), so the whole catalog is covered over a few runs.
# Meat, poultry and fish departments (scanned in group 1 after the priority sections).
MEAT_TARGETS = [
    ("لحوم ودواجن", "/mafegy/ar/c/FEGY1670000"),
    ("سمك ومأكولات بحرية", "/mafegy/ar/c/FEGY1640000"),
    ("مقبلات لحوم", "/mafegy/ar/c/FEGY1620000"),
    ("لحوم ودواجن مجمدة", "/mafegy/ar/c/FEGY6050000"),
    ("سمك مجمد", "/mafegy/ar/c/FEGY6010100"),
]

CATALOG = [
    ("السوبر ماركت (كامل)", "/mafegy/ar/c/FEGY1700000"),
    ("أطعمة طازجة", "/mafegy/ar/c/FEGY1600000"),
    ("المخبوزات", "/mafegy/ar/c/FEGY1610000"),
    ("المشروبات (كامل)", "/mafegy/ar/c/FEGY1500000"),
    ("أغذية عضوية وحيوية", "/mafegy/ar/c/FEGY1200000"),
    ("مستلزمات الأطفال (كامل)", "/mafegy/ar/c/FEGY1000000"),
    ("أطعمة مجمدة (كامل)", "/mafegy/ar/c/FEGY6000000"),
    ("الجمال والعناية الشخصية", "/mafegy/ar/c/NFEGY2000000"),
    ("أدوات التنظيف المنزلية", "/mafegy/ar/c/NFEGY3000000"),
    ("منتجات المنزل والحدائق", "/mafegy/ar/c/NFEGY8000000"),
    ("الإلكترونيات والأجهزة المنزلية", "/mafegy/ar/c/NFEGY4000000"),
    ("موبيلات والكترونيات", "/mafegy/ar/c/NFEGY1200000"),
    ("ملابس وحقائب", "/mafegy/ar/c/NFEGY5000000"),
    ("ألعاب أطفال", "/mafegy/ar/c/NFEGY1400000"),
    ("أدوات مدرسية ومكتبية", "/mafegy/ar/c/NFEGY1300000"),
    ("منتجات ورقية", "/mafegy/ar/c/NFEGY9000000"),
]
# Parallel groups: 1 = priority + promo pages, 2-4 = full catalog by department.
GROUP = int((os.environ.get("GROUP") or "1").strip())
GROUP_CATALOG = {
    1: [],
    2: ["السوبر ماركت (كامل)", "المشروبات (كامل)"],
    3: ["أطعمة طازجة", "المخبوزات", "أغذية عضوية وحيوية",
        "مستلزمات الأطفال (كامل)", "أطعمة مجمدة (كامل)", "الجمال والعناية الشخصية"],
    4: ["أدوات التنظيف المنزلية", "منتجات المنزل والحدائق", "الإلكترونيات والأجهزة المنزلية",
        "موبيلات والكترونيات", "ملابس وحقائب", "ألعاب أطفال",
        "أدوات مدرسية ومكتبية", "منتجات ورقية"],
}
OUT_DIR = "out"

# Delivery area = Alexandria (cookies the site sets when you pick
# "Alexandria Governorate, Egypt" as the delivery location).
AREA_NAME = "Alexandria Governorate, Egypt"
AREA_COOKIES = {
    "mafegy-preferred-delivery-area": AREA_NAME,
    "lat": "31.2455623",
    "long": "29.9671317",
    "posInfo": "express=209_Zone02,food=209_Zone01,nonfood=299_Zone02",
    "posInfo2": "express=209_Zone02,food=209_Zone01,nonfood=299_Zone02",
    "tabInfo": "SLOTTED|DEFAULT|MKP_GLOBAL#ANY,EXPRESS|BW#ANY",
}
PRIORITY_PAGES = int((os.environ.get("PRIORITY_PAGES") or "8").strip())
MAX_CATALOG_PAGES = 400
CURSOR_KEY = "__cursor__"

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
    page.wait_for_timeout(1500)
    # settle lazy content
    page.mouse.wheel(0, 1500)
    page.wait_for_timeout(1000)
    return page.evaluate(CARD_JS)


def scan_main():
    from playwright.sync_api import sync_playwright
    state = load_state()
    cur = state.get(f"__cursor_g{GROUP}__") or {}
    scanned_ids = set()
    per_label = {}
    deals = {}
    stats = {"nav_failures": 0, "blocked": False}

    def collect(items, label):
        for it in items:
            d = it["discount"]
            if not d or d < MIN_DISCOUNT or not it["price"]:
                continue
            old = deals.get(it["id"])
            if old and (old["label"] in PRIORITY_LABELS or label not in PRIORITY_LABELS):
                continue
            deals[it["id"]] = dict(it, label=label)

    def run_target(page, label, path, start_page, max_pages):
        seen_first = None
        pnum = start_page
        while pnum < start_page + max_pages:
            if time_up():
                return pnum, False
            sep = "&" if "?" in path else "?"
            url = f"{BASE}{path}" + (f"{sep}currentPage={pnum}" if pnum else "")
            try:
                items = scan(page, url)
            except NavBlocked as e:
                stats["nav_failures"] += 1
                print(f"navigation failed {url}: {e}")
                return pnum, True
            except Exception as e:
                print(f"scan failed {url}: {e}")
                return pnum, True
            body_txt = ""
            try:
                body_txt = page.inner_text("body")[:500]
            except Exception:
                pass
            if re.search(r"Access Denied|blocked|unusual activity|captcha", body_txt, re.I):
                stats["blocked"] = True
                print("anti-bot page detected at", url)
                return pnum, True
            if not items:
                return pnum, True
            if seen_first and items[0]["id"] == seen_first:
                return pnum, True
            seen_first = items[0]["id"]
            if not stats.get("area"):
                try:
                    stats["area"] = page.evaluate(
                        "() => ({c: document.cookie.split('; ').filter(x => /^(mafegy-preferred-delivery-area|posInfo)=/.test(x)).join(' ; '),"
                        " h: (document.querySelector('header')||document.body).innerText.slice(0,200).replace(/\\n/g,' | ')})")
                    print("AREA CHECK:", stats["area"])
                except Exception as e:
                    stats["area"] = {"c": "", "h": f"err {e}"}
            fresh = [i for i in items if i["id"] not in scanned_ids]
            scanned_ids.update(i["id"] for i in items)
            per_label[label] = per_label.get(label, 0) + len(fresh)
            collect(items, label)
            pnum += 1
        return pnum, False

    def ok():
        return not time_up() and not stats["blocked"] and stats["nav_failures"] < 3

    mine = [(l, p) for l, p in CATALOG if l in GROUP_CATALOG.get(GROUP, [])]
    cat_idx = cur.get("idx", 0) % len(mine) if mine else 0
    cat_page = cur.get("page", 0)
    cat_stop = ""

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
        ctx.add_cookies([
            {"name": k, "value": v, "domain": ".carrefouregypt.com", "path": "/"}
            for k, v in AREA_COOKIES.items()
        ])
        page = ctx.new_page()

        if GROUP == 1:
            for label, path in PRIORITY_TARGETS:
                if not ok():
                    break
                run_target(page, label, path, 0, PRIORITY_PAGES)
            for label, path in MEAT_TARGETS:
                if not ok():
                    break
                run_target(page, label, path, 0, PRIORITY_PAGES)
            for label, path in REGULAR_TARGETS:
                if not ok():
                    break
                run_target(page, label, path, 0, MAX_PAGES)
        else:
            steps = 0
            while mine and ok() and steps < len(mine) * 2:
                label, path = mine[cat_idx]
                nxt, finished = run_target(page, label, path, cat_page, MAX_CATALOG_PAGES)
                if finished:
                    cat_idx = (cat_idx + 1) % len(mine)
                    cat_page = 0
                    steps += 1
                else:
                    cat_page = nxt
                    cat_stop = f"{label} صفحة {nxt}"
                    break
        browser.close()

    os.makedirs(OUT_DIR, exist_ok=True)
    res = {
        "group": GROUP,
        "scanned_ids": sorted(scanned_ids),
        "per_label": per_label,
        "deals": list(deals.values()),
        "cursor": {"idx": cat_idx, "page": cat_page, "stop": cat_stop} if mine else None,
        "blocked": stats["blocked"],
        "nav_failures": stats["nav_failures"],
        "seconds": int(time.time() - START_TS),
        "area": stats.get("area"),
    }
    with open(f"{OUT_DIR}/group_{GROUP}.json", "w", encoding="utf-8") as f:
        json.dump(res, f, ensure_ascii=False)
    print(f"group {GROUP}: scanned {len(scanned_ids)} deals {len(deals)} blocked={stats['blocked']} "
          f"nav_failures={stats['nav_failures']} seconds={res['seconds']} stop={cat_stop}")


def report_main():
    state = load_state()
    groups = []
    for fn in sorted(glob.glob(f"{OUT_DIR}/group_*.json")):
        try:
            with open(fn, "r", encoding="utf-8") as f:
                groups.append(json.load(f))
        except Exception as e:
            print("bad group file", fn, e)
    all_ids = set()
    per_label = {}
    deals = {}
    for g in groups:
        all_ids.update(g["scanned_ids"])
        for k, v in g["per_label"].items():
            per_label[k] = per_label.get(k, 0) + v
        for d in g["deals"]:
            old = deals.get(d["id"])
            if old and (old["label"] in PRIORITY_LABELS or d["label"] not in PRIORITY_LABELS):
                continue
            deals[d["id"]] = d
        if g.get("cursor"):
            state[f"__cursor_g{g['group']}__"] = {
                "idx": g["cursor"]["idx"], "page": g["cursor"]["page"], "ts": time.time()}
    scanned = len(all_ids)
    if scanned == 0:
        print("BLOCKED or nothing scanned: no Telegram summary sent.")
        for g in groups:
            print("group", g["group"], "blocked", g["blocked"], "nav_failures", g["nav_failures"])
        save_state(state)
        return

    alerts = 0
    prio_alerts = 0
    top = 0
    ordered = sorted(deals.values(), key=lambda x: (x["label"] not in PRIORITY_LABELS, -x["discount"]))
    for it in ordered:
        d = it["discount"]
        top = max(top, d)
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
        label = it["label"]
        prio = label in PRIORITY_LABELS
        link = urllib.parse.urljoin(BASE, it["href"].split("?")[0])
        msg = (
            f"{'⭐ ' if prio else ''}🛒 <b>خصم {d}% في كارفور</b>\n"
            f"{esc(it['name'])}\n"
            f"💰 <b>{fmt(it['price'])} جنيه</b>"
            + (f" بدل <s>{fmt(it['old'])}</s>" if it["old"] else "")
            + f"\n🏷 القسم: <b>{esc(label)}</b>\n🔗 {link}"
        )
        if tg_send(msg):
            alerts += 1
            if prio:
                prio_alerts += 1
            time.sleep(1)
    save_state(state)

    prio_counts = [f"{esc(l)} {per_label.get(l, 0)}" for l, _ in PRIORITY_TARGETS]
    cat_labels = {c[0] for c in CATALOG}
    cat_total = sum(v for k, v in per_label.items() if k in cat_labels)
    stops = [g["cursor"]["stop"] for g in groups if g.get("cursor") and g["cursor"].get("stop")]
    bad = [str(g["group"]) for g in groups if g["blocked"] or g["nav_failures"]]
    areas = [g.get("area") or {} for g in groups]
    area_ok = [("Alexandria" in (a.get("h", "") + a.get("c", ""))) and ("209_Zone" in a.get("c", "")) for a in areas]
    area_line = ("📍 المنطقة: الإسكندرية ✅" if area_ok and all(area_ok)
                 else f"📍 المنطقة: ⚠️ مش متأكد ({sum(area_ok)}/{len(area_ok)} مجموعات إسكندرية)")
    status = "سليمة ✅" if not bad else f"مجموعات فيها مشاكل ⚠️: {', '.join(bad)}"
    summary = (
        f"🏁 انتهت جولة كارفور:\n"
        f"• المنتجات المفحوصة: {scanned} (في {len(groups)} مجموعات متوازية)\n"
        f"• الأقسام المفضلة ⭐: " + " | ".join(prio_counts) + "\n"
        f"• الكتالوج الكامل: {cat_total} منتج"
        + (f" (وقفت عند: {' / '.join(esc(s) for s in stops)}، وهكمّل منها)" if stops else " (خلصت لفة كاملة)")
        + "\n"
        f"• العروض المُرسلة: {alerts} (منها ⭐ {prio_alerts})\n"
        f"• أعلى خصم: {top}%\n"
        f"• {area_line}\n"
        f"• حالة الجلسة: {status}"
    )
    tg_send(summary)
    print(summary)


if __name__ == "__main__":
    mode = (sys.argv[1] if len(sys.argv) > 1 else "scan")
    if mode == "report":
        report_main()
    else:
        scan_main()
