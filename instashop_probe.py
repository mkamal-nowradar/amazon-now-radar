#!/usr/bin/env python3
"""Probe whether a GitHub runner can read instashop.com Egypt at all.
Prints only status codes, page titles and flag words. Never prints page content."""
import re
import sys
import requests

URL = "https://instashop.com/en-eg/client/fathalla-market-revera"
UA = ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) "
      "Chrome/157.0.0.0 Safari/537.36")
FLAGS = ["Just a moment", "Attention Required", "Access Denied",
         "you have been blocked", "Enable JavaScript"]


def report(kind, status, html, extra=""):
    title = ""
    m = re.search(r"<title[^>]*>(.*?)</title>", html or "", re.S | re.I)
    if m:
        title = " ".join(m.group(1).split())[:120]
    hits = [f for f in FLAGS if f.lower() in (html or "").lower()]
    prices = len(re.findall(r"EGP\s?\d", html or ""))
    print(f"[{kind}] status={status} bytes={len(html or '')} title={title!r} "
          f"flags={hits} egp_markers={prices} {extra}", flush=True)


def run_http():
    try:
        r = requests.get(URL, headers={"User-Agent": UA,
                                       "Accept-Language": "en-US,en;q=0.9"},
                         timeout=40)
        report("http", r.status_code, r.text)
    except Exception as e:
        print(f"[http] error {type(e).__name__}: {e}", flush=True)


def run_browser():
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        b = p.chromium.launch(headless=False, args=["--no-sandbox", "--disable-gpu"])
        ctx = b.new_context(user_agent=UA, locale="en-US",
                            viewport={"width": 1400, "height": 1000},
                            geolocation={"latitude": 31.2088134, "longitude": 29.9128572},
                            permissions=["geolocation"])
        pg = ctx.new_page()
        try:
            resp = pg.goto(URL, wait_until="domcontentloaded", timeout=60000)
            status = resp.status if resp else 0
            for _ in range(6):
                pg.wait_for_timeout(5000)
                if pg.title() and "moment" not in pg.title().lower():
                    break
            html = pg.content()
            stores = pg.eval_on_selector_all('a[href*="/client/"]', "els => els.length")
            cats = pg.eval_on_selector_all('a[href*="/category/"]', "els => els.length")
            report("browser", status, html, extra=f"client_links={stores} category_links={cats}")
        except Exception as e:
            print(f"[browser] error {type(e).__name__}: {e}", flush=True)
        finally:
            b.close()


if __name__ == "__main__":
    (run_browser if (len(sys.argv) > 1 and sys.argv[1] == "browser") else run_http)()
