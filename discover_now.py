import json, re, time, urllib.parse
from playwright.sync_api import sync_playwright
import amazon_now_bot as b

def main():
    cookies = b.parse_playwright_cookies(b.AMAZON_COOKIES)
    if not cookies:
        print("no cookies"); return
    known = {}
    for name, u in b.NOW_TARGETS:
        m = re.search(r"nodeId=(\d+)", u)
        if m: known[m.group(1)] = name
    pages = [("hub", u) for u in b.NOW_HUB_URLS] + [(n, u) for n, u in b.NOW_TARGETS if "/explore/category" in u]
    found = {}
    stop = False
    with sync_playwright() as p:
        br = p.chromium.launch(headless=True, args=["--disable-blink-features=AutomationControlled", "--no-sandbox"])
        ctx = br.new_context(user_agent="Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Mobile Safari/537.36",
                             locale="ar-EG", viewport={"width": 412, "height": 915},
                             extra_http_headers={"Accept-Language": "ar-EG,ar;q=0.9,en-US;q=0.8"})
        ctx.add_cookies(cookies)
        page = ctx.new_page()
        b.warmup_session(page)
        b.check_area(page)
        for src, u in pages:
            try:
                page.goto(u, wait_until="domcontentloaded", timeout=35000)
                time.sleep(2.5)
                t = (page.title() or "") + " " + page.url
                if "/ap/signin" in page.url or "captcha" in t.lower() or "robot" in t.lower():
                    print("STOP: sign-in or challenge at", src); stop = True; break
                for _ in range(6):
                    page.evaluate("window.scrollBy(0, 900)"); time.sleep(0.7)
                links = page.evaluate("""() => {
                  const out = [];
                  for (const a of document.querySelectorAll('a[href]')) {
                    const h = a.href || '';
                    if (h.includes('/tez/browse/explore/category') || h.includes('/tez/browse/search')) out.push({h, t: (a.innerText || a.getAttribute('aria-label') || '').trim()});
                  }
                  const html = document.documentElement.innerHTML;
                  const re = /nodeId=(\\d{9,})/g; let m; const ids = new Set();
                  while ((m = re.exec(html)) !== null) ids.add(m[1]);
                  return {links: out, ids: Array.from(ids)};
                }""")
                for l in links["links"]:
                    q = urllib.parse.parse_qs(urllib.parse.urlparse(l["h"].replace("&amp;", "&")).query)
                    n = (q.get("nodeId") or [""])[0]
                    if n and n not in known:
                        e = found.setdefault(n, {"nodeId": n, "text": "", "title": (q.get("title") or [""])[0], "from": []})
                        if len(l["t"]) > len(e["text"]): e["text"] = re.sub(r"\s+", " ", l["t"])[:60]
                        if src not in e["from"]: e["from"].append(src)
                for n in links["ids"]:
                    if n not in known and n not in found:
                        found[n] = {"nodeId": n, "text": "", "title": "", "from": [src]}
                print(f"scanned {src[:30]}: links={len(links['links'])} ids={len(links['ids'])} new_total={len(found)}")
            except Exception as e:
                print("err", src[:30], str(e)[:80])
            time.sleep(1.5)
        br.close()
    json.dump(sorted(found.values(), key=lambda x: x["nodeId"]), open("discover_now_out.json", "w"), ensure_ascii=False, indent=1)
    print("DONE", len(found), "candidates", "(stopped early)" if stop else "")

main()
