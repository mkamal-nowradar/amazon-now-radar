import os
import re
import json
import time
import urllib.parse
import requests
from dotenv import load_dotenv
from playwright.sync_api import sync_playwright

load_dotenv()

TELEGRAM_TOKEN = (os.environ.get("NOW_TELEGRAM_TOKEN") or os.environ.get("TELEGRAM_TOKEN") or "").strip()
CHAT_ID = (os.environ.get("NOW_CHAT_ID") or os.environ.get("CHAT_ID") or "").strip()
AMAZON_COOKIES = os.environ.get("AMAZON_COOKIES", "").strip()
SCAN_GROUP = (os.environ.get("SCAN_GROUP") or "all").strip().lower()

DEFAULT_MIN_DISCOUNT = int((os.environ.get("MIN_DISCOUNT_PERCENT") or "35").strip())
REPEAT_HIGH_DISCOUNT_MIN = int((os.environ.get("REPEAT_HIGH_DISCOUNT_MIN") or "60").strip())
STRICT_NO_REPEAT = True
EXTRA_DROP_THRESHOLD = 0.20
CACHE_TTL_DAYS = 7
COOKIE_ALERT_COOLDOWN = 12 * 3600

NO_REPEAT_ASINS = set()
NO_REPEAT_URLS = [
    "https://amzn.eu/d/00XTz7bq",
    "https://amzn.eu/d/04LNu8Np",
    "https://amzn.eu/d/09s4ZL9s",
    "https://amzn.eu/d/0dYWL4RC",
    "https://amzn.eu/d/05ki1bTg",
    "https://amzn.eu/d/0fwyFL3j",
    "https://amzn.eu/d/0j8NJXm1",
]
NO_REPEAT_KEYWORDS = []

MAX_RUN_SECONDS = int((os.environ.get("MAX_RUN_SECONDS") or "1140").strip())
AUTO_DISCOVER_EXTRA_LINKS = True
MAX_SCROLL_STEPS = 60

STATE_FILE = f"sent_now_{SCAN_GROUP}.json" if SCAN_GROUP in ("a", "b", "c") else "sent_now.json"
QC_BRAND = "sAuWWBROaG"

SHORT_LINK_HOSTS = ("link.amazon", "amzn.to", "a.co", "amzn.eu", "amzn.in")

NOW_HUB_URLS = [
    f"https://www.amazon.eg/-/en/tez/browse/?_encoding=UTF8&qcbrand={QC_BRAND}&ref_=eg_cat_halo_bau_now",
    "https://www.amazon.eg/tez",
]

NOW_TARGETS = [
    ("أقوى العروض (Top Deals)", f"https://www.amazon.eg/tez/browse/explore/category?qcbrand={QC_BRAND}&nodeId=220630950031&title=Top+Deals&ref=EG_Tez_SF_Top_deals"),
    ("عروض إضافية 1", f"https://www.amazon.eg/tez/browse/explore/category?qcbrand={QC_BRAND}&nodeId=223577117031"),
    ("عروض إضافية 2", f"https://www.amazon.eg/tez/browse/explore/category?qcbrand={QC_BRAND}&nodeId=223985148031"),
    ("عروض إضافية 3", f"https://www.amazon.eg/tez/browse/explore/category?qcbrand={QC_BRAND}&nodeId=224491782031"),
    ("الشيبسي والفشار (Chips & Pop-Corn)", f"https://www.amazon.eg/tez/browse/explore/category?qcbrand={QC_BRAND}&nodeId=214837371031&title=Chips+%26+Pop-Corn"),
    ("المربى والعسل والسبريد (Jams, Honey & Spreads)", f"https://www.amazon.eg/tez/browse/explore/category?qcbrand={QC_BRAND}&nodeId=215093297031&title=Jams%2C+Honey+%26+Spreads"),
    ("الكوكيز والبسكويت (Cookies & Biscuits)", f"https://www.amazon.eg/tez/browse/explore/category?qcbrand={QC_BRAND}&nodeId=215093318031&title=Cookies+and+Biscuits"),
    ("الصحة (Health)", f"https://www.amazon.eg/tez/browse/explore/category?qcbrand={QC_BRAND}&nodeId=215032325031&ref=EG_Tez_SF_SBC_Health"),
    ("الإلكترونيات والموبايلات", f"https://www.amazon.eg/tez/browse/explore/category?qcbrand={QC_BRAND}&nodeId=212925567031&title=Electronics"),
    ("الشوكولاتة والحلويات", f"https://www.amazon.eg/tez/browse/explore/category?qcbrand={QC_BRAND}&nodeId=215093316031&title=Chocolate+and+Candies"),
    ("السناكس والحلويات", f"https://www.amazon.eg/tez/browse/explore/category?qcbrand={QC_BRAND}&nodeId=215093298031&title=Snack+%26+Sweets"),
    ("القهوة والشاي", f"https://www.amazon.eg/tez/browse/explore/category?qcbrand={QC_BRAND}&nodeId=212925569031&title=Coffee+and+Tea"),
    ("خزين المطبخ والبقالة", f"https://www.amazon.eg/tez/browse/explore/category?qcbrand={QC_BRAND}&nodeId=212925568031&title=Food+Cupboard"),
    ("الألبان والبيض", f"https://www.amazon.eg/tez/browse/explore/category?qcbrand={QC_BRAND}&nodeId=215052334031&title=Bakery"),
    ("الخضروات والفاكهة", f"https://www.amazon.eg/tez/browse/explore/category?qcbrand={QC_BRAND}&nodeId=214841697031&title=Fruits+and+Vegetables"),
    ("الجمال والعناية الشخصية", f"https://www.amazon.eg/tez/browse/explore/category?qcbrand={QC_BRAND}&nodeId=215021840031&ref=SA_Tez_SF_SBC_Beauty"),
    ("الصحة والعافية", f"https://www.amazon.eg/tez/browse/explore/category?qcbrand={QC_BRAND}&nodeId=215021841031&title=Health"),
    ("مستلزمات المنزل", f"https://www.amazon.eg/tez/browse/explore/category?qcbrand={QC_BRAND}&nodeId=215103357031&ref=SA_Tez_SF_SBC_Home"),
    ("المشروبات والعصائر", f"https://www.amazon.eg/tez/browse/explore/category?qcbrand={QC_BRAND}&nodeId=212925566031&ref=EG_Tez_SF_SBC_Beverages"),
    ("المخبوزات الطازجة", f"https://www.amazon.eg/tez/browse/explore/category?qcbrand={QC_BRAND}&nodeId=215052333031&ref=EG_Tez_SF_SBC_Bakery"),
    ("الدواجن واللحوم والأسماك", f"https://www.amazon.eg/tez/browse/explore/category?qcbrand={QC_BRAND}&nodeId=214841696031&ref=EG_Tez_SF_SBC_CMF"),
    ("الأطفال والرضع", f"https://www.amazon.eg/tez/browse/explore/category?qcbrand={QC_BRAND}&nodeId=215093317031&title=Baby"),
    ("بحث ناو: Molfix", f"https://www.amazon.eg/tez/browse/search?qcbrand={QC_BRAND}&searchKeyword=Molfix"),
    ("بحث ناو: Cadbury", f"https://www.amazon.eg/tez/browse/search?qcbrand={QC_BRAND}&searchKeyword=Cadbury"),
    ("بحث ناو: Trets", f"https://www.amazon.eg/tez/browse/search?qcbrand={QC_BRAND}&searchKeyword=Trets"),
    ("بحث ناو: Tide", f"https://www.amazon.eg/tez/browse/search?qcbrand={QC_BRAND}&searchKeyword=Tide"),
    ("قسم ناو (215021807031)", f"https://www.amazon.eg/tez/browse/explore/category?qcbrand={QC_BRAND}&nodeId=215021807031"),
    ("قسم ناو (215021827031)", f"https://www.amazon.eg/tez/browse/explore/category?qcbrand={QC_BRAND}&nodeId=215021827031"),
    ("قسم ناو (223612209031)", f"https://www.amazon.eg/tez/browse/explore/category?qcbrand={QC_BRAND}&nodeId=223612209031"),
    ("بحث ناو: Pepsi", f"https://www.amazon.eg/tez/browse/search?qcbrand={QC_BRAND}&searchKeyword=Pepsi"),
    ("بحث ناو: Juhayna", f"https://www.amazon.eg/tez/browse/search?qcbrand={QC_BRAND}&searchKeyword=Juhayna"),
    ("بحث ناو: Persil", f"https://www.amazon.eg/tez/browse/search?qcbrand={QC_BRAND}&searchKeyword=Persil"),
    ("بحث ناو: Pampers", f"https://www.amazon.eg/tez/browse/search?qcbrand={QC_BRAND}&searchKeyword=Pampers"),
    ("بحث ناو: Nescafe", f"https://www.amazon.eg/tez/browse/search?qcbrand={QC_BRAND}&searchKeyword=Nescafe"),
    ("بحث ناو: Lipton", f"https://www.amazon.eg/tez/browse/search?qcbrand={QC_BRAND}&searchKeyword=Lipton"),
    ("بحث ناو: Indomie", f"https://www.amazon.eg/tez/browse/search?qcbrand={QC_BRAND}&searchKeyword=Indomie"),
    ("بحث ناو: Dettol", f"https://www.amazon.eg/tez/browse/search?qcbrand={QC_BRAND}&searchKeyword=Dettol"),
    ("بحث ناو: Pantene", f"https://www.amazon.eg/tez/browse/search?qcbrand={QC_BRAND}&searchKeyword=Pantene"),
    ("بحث ناو: Lays", f"https://www.amazon.eg/tez/browse/search?qcbrand={QC_BRAND}&searchKeyword=Lays"),
    ("بحث ناو: Oreo", f"https://www.amazon.eg/tez/browse/search?qcbrand={QC_BRAND}&searchKeyword=Oreo"),
    ("بحث ناو: Nestle", f"https://www.amazon.eg/tez/browse/search?qcbrand={QC_BRAND}&searchKeyword=Nestle"),
    ("بحث ناو: Almarai", f"https://www.amazon.eg/tez/browse/search?qcbrand={QC_BRAND}&searchKeyword=Almarai"),
    ("بحث ناو: Knorr", f"https://www.amazon.eg/tez/browse/search?qcbrand={QC_BRAND}&searchKeyword=Knorr"),
    ("بحث ناو: Nivea", f"https://www.amazon.eg/tez/browse/search?qcbrand={QC_BRAND}&searchKeyword=Nivea"),
    ("بحث ناو: Dove", f"https://www.amazon.eg/tez/browse/search?qcbrand={QC_BRAND}&searchKeyword=Dove"),
    ("بحث ناو: Ariel", f"https://www.amazon.eg/tez/browse/search?qcbrand={QC_BRAND}&searchKeyword=Ariel"),
    ("بحث ناو: Fairy", f"https://www.amazon.eg/tez/browse/search?qcbrand={QC_BRAND}&searchKeyword=Fairy"),
    ("بحث ناو: Sunsilk", f"https://www.amazon.eg/tez/browse/search?qcbrand={QC_BRAND}&searchKeyword=Sunsilk"),
    ("بحث ناو: Heinz", f"https://www.amazon.eg/tez/browse/search?qcbrand={QC_BRAND}&searchKeyword=Heinz"),
    ("بحث ناو: Always", f"https://www.amazon.eg/tez/browse/search?qcbrand={QC_BRAND}&searchKeyword=Always"),
]

META_KEYS = {
    "__COOKIE_ALERT_TS__",
    "__NEXT_IDX__",
    "__CUSTOM_DISCOUNT__",
    "__LAST_TG_UPDATE_ID__",
    "__CUSTOM_TARGETS__",
    "__LAST_STATS__",
}


def extract_asin_from_url(url):
    if not url:
        return ""
    m = re.search(r"(?:/dp/|/gp/product/|/product/|asin=)([B0-9][A-Z0-9]{9})", url, re.IGNORECASE)
    return m.group(1).upper() if m else ""


def build_no_repeat_asins(page=None):
    blocked = {a.strip().upper() for a in NO_REPEAT_ASINS if a and a.strip()}
    headers = {
        "User-Agent": "Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Mobile Safari/537.36",
        "Accept-Language": "ar-EG,ar;q=0.9,en-US;q=0.8",
    }
    for raw_url in NO_REPEAT_URLS:
        u = (raw_url or "").strip()
        if not u:
            continue
        asin = extract_asin_from_url(u)
        if asin:
            blocked.add(asin)
            continue

        try:
            resp = requests.get(u, headers=headers, allow_redirects=True, timeout=15)
            asin = extract_asin_from_url(resp.url or "")
            if asin:
                blocked.add(asin)
                continue
        except Exception:
            pass

        if page is not None:
            try:
                page.goto(u, wait_until="domcontentloaded", timeout=20000)
                time.sleep(1.2)
                asin = extract_asin_from_url(page.url or "")
                if asin:
                    blocked.add(asin)
            except Exception:
                pass

    return blocked


def normalize_title_key(title):
    cleaned = re.sub(r"[^\w\u0600-\u06FF]+", " ", (title or "").lower()).strip()
    cleaned = re.sub(r"\s+", " ", cleaned)
    return "TITLE_" + cleaned[:28] if cleaned else ""


def build_product_keys(asin, prod_id, img_id, title):
    keys = []
    if asin:
        keys.append(f"ASIN_{asin}")
    if prod_id:
        keys.append(f"PROD_{prod_id}")
    if img_id:
        keys.append(f"IMG_{img_id}")
    tkey = normalize_title_key(title)
    if tkey:
        keys.append(tkey)
    seen = set()
    uniq = []
    for k in keys:
        if k not in seen:
            seen.add(k)
            uniq.append(k)
    return uniq


def load_and_clean_sent():
    now = int(time.time())
    cutoff = now - (CACHE_TTL_DAYS * 86400)
    data = {}
    sources_to_check = [STATE_FILE]
    if STATE_FILE != "sent_now.json" and os.path.exists("sent_now.json"):
        sources_to_check.insert(0, "sent_now.json")

    for src in sources_to_check:
        if os.path.exists(src):
            try:
                with open(src, "r", encoding="utf-8") as f:
                    raw = json.load(f)
                    if isinstance(raw, dict):
                        data.update(raw)
            except Exception:
                pass

    cleaned = {}
    for k, v in data.items():
        if k == "__COOKIE_ALERT_TS__":
            if isinstance(v, (int, float)) and (now - v) < 86400:
                cleaned[k] = v
            continue
        if k in ("__NEXT_IDX__", "__CUSTOM_DISCOUNT__", "__LAST_TG_UPDATE_ID__"):
            if isinstance(v, int) and v >= 0:
                cleaned[k] = v
            continue
        if k == "__CUSTOM_TARGETS__":
            if isinstance(v, list):
                cleaned[k] = [
                    x for x in v
                    if isinstance(x, dict) and x.get("name") and str(x.get("url", "")).startswith("http")
                ]
            continue
        if k == "__LAST_STATS__":
            if isinstance(v, dict):
                cleaned[k] = v
            continue
        if isinstance(v, dict):
            if v.get("ts", 0) >= cutoff and "price" in v:
                cleaned[k] = v
        elif isinstance(v, (int, float)):
            cleaned[k] = {"price": v, "ts": now}
    return cleaned


def get_saved_price(sent_deals, key):
    val = sent_deals.get(key)
    if isinstance(val, dict):
        return val.get("price")
    if isinstance(val, (int, float)):
        return val
    return None


def record_deal_keys(sent_deals, keys, price):
    ts = int(time.time())
    for k in keys:
        sent_deals[k] = {"price": price, "ts": ts}


def save_sent(data):
    tmp_file = f"{STATE_FILE}.tmp"
    with open(tmp_file, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(tmp_file, STATE_FILE)


def save_stats(stats_dict, sent_deals=None):
    if isinstance(sent_deals, dict):
        if os.path.exists("sent_now.json"):
            try:
                with open("sent_now.json", "r", encoding="utf-8") as f:
                    shared = json.load(f)
                for mk in ("__CUSTOM_DISCOUNT__", "__CUSTOM_TARGETS__", "__LAST_TG_UPDATE_ID__"):
                    if mk in shared:
                        sent_deals[mk] = shared[mk]
            except Exception:
                pass
        stats_dict["area"] = AREA_INFO.get("bucket", "NOT_CHECKED")
        sent_deals["__LAST_STATS__"] = stats_dict
        save_sent(sent_deals)


def get_custom_targets(sent_deals):
    raw = sent_deals.get("__CUSTOM_TARGETS__", [])
    out = []
    if isinstance(raw, list):
        for item in raw:
            if isinstance(item, dict) and item.get("name") and item.get("url"):
                out.append((str(item["name"]).strip(), str(item["url"]).strip()))
    return out


def is_short_or_special_url(url):
    try:
        host = (urllib.parse.urlparse(url).hostname or "").lower()
    except Exception:
        return False
    return any(h in host for h in SHORT_LINK_HOSTS)


def resolve_short_target_url(page, url):
    if not is_short_or_special_url(url):
        return url

    headers = {
        "User-Agent": "Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Mobile Safari/537.36",
        "Accept-Language": "ar-EG,ar;q=0.9,en-US;q=0.8",
    }

    try:
        resp = requests.get(url, headers=headers, allow_redirects=True, timeout=15)
        final_u = (resp.url or "").strip()
        if final_u.startswith("http") and not is_short_or_special_url(final_u):
            return final_u
    except Exception:
        pass

    try:
        page.goto(url, wait_until="domcontentloaded", timeout=20000)
        time.sleep(1.5)
        cur_u = (page.url or "").strip()
        if cur_u.startswith("http") and not is_short_or_special_url(cur_u) and cur_u != url:
            return cur_u
    except Exception:
        pass

    return None


def sync_saved_settings(sent_deals):
    custom_disc = sent_deals.get("__CUSTOM_DISCOUNT__")
    if isinstance(custom_disc, int):
        print(f"⚙️ استخدام نسبة خصم مخصصة محفوظة: {custom_disc}%")
    custom_targets = get_custom_targets(sent_deals)
    if custom_targets:
        print(f"➕ تم تحميل {len(custom_targets)} قسم مضاف مسبقاً.")


def send_telegram_text(text, target_cid=None):
    if not TELEGRAM_TOKEN or not CHAT_ID:
        return False
    url = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendMessage"
    cids = [target_cid] if target_cid else [c.strip() for c in CHAT_ID.split(",") if c.strip()]
    sent_ok = False
    for cid in cids:
        try:
            r = requests.post(url, json={"chat_id": cid, "text": text, "disable_web_page_preview": True}, timeout=15)
            if r.status_code == 200:
                sent_ok = True
        except Exception:
            pass
    return sent_ok


def send_round_summary(checked_count, sent_count, max_discount, session_ok, group_name=""):
    status_text = "سليمة ✅" if session_ok else "تحذير ⚠️"
    suffix = f" [{group_name.upper()}]" if group_name and group_name != "all" else ""
    summary = (
        f"🏁 انتهت جولة Amazon Now{suffix}:\n"
        f"• المنتجات المفحوصة: {checked_count}\n"
        f"• العروض المُرسلة: {sent_count}\n"
        f"• أعلى خصم: {max_discount}%\n"
        f"• حالة الجلسة: {status_text}"
    )
    send_telegram_text(summary)


def send_telegram_deal(caption, img_url="", buttons=None):
    if not TELEGRAM_TOKEN or not CHAT_ID:
        return False

    photo_api = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendPhoto"
    msg_api = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendMessage"
    reply_markup = {"inline_keyboard": buttons} if buttons else None
    hi_res_img = re.sub(r"\._[^.]+_\.", "._SL500_.", img_url) if img_url else ""

    sent_ok = False
    for cid in [c.strip() for c in CHAT_ID.split(",") if c.strip()]:
        delivered = False
        if hi_res_img:
            try:
                payload = {"chat_id": cid, "photo": hi_res_img, "caption": caption[:1020]}
                if reply_markup:
                    payload["reply_markup"] = reply_markup
                r = requests.post(photo_api, json=payload, timeout=15)
                if r.status_code == 200:
                    delivered = True
                    sent_ok = True
            except Exception:
                pass

        if not delivered:
            try:
                payload = {"chat_id": cid, "text": caption, "disable_web_page_preview": False}
                if reply_markup:
                    payload["reply_markup"] = reply_markup
                r = requests.post(msg_api, json=payload, timeout=15)
                if r.status_code == 200:
                    sent_ok = True
            except Exception:
                pass
    return sent_ok


def maybe_send_cookie_alert(sent_deals, reason):
    now = int(time.time())
    last_ts = sent_deals.get("__COOKIE_ALERT_TS__", 0)
    if (now - last_ts) >= COOKIE_ALERT_COOLDOWN:
        alert_msg = (
            "⚠️ تنبيه من رادار Amazon Now!\n\n"
            f"السبب: {reason}\n"
            "🔑 الجلسة تحتاج تجديد: افتح تبويب متخفي (Incognito)، سجل دخول في amazon.eg مع تفعيل (تذكرني / Keep me signed in ✅)، انسخ الكوكيز واقفل التبويب دون تسجيل خروج، ثم حدّث AMAZON_COOKIES."
        )
        if send_telegram_text(alert_msg):
            sent_deals["__COOKIE_ALERT_TS__"] = now


def parse_playwright_cookies(raw_json):
    if not raw_json:
        return []
    try:
        raw_list = json.loads(raw_json)
    except Exception:
        print("⚠️ صيغة AMAZON_COOKIES غير صحيحة!")
        return []

    now_sec = int(time.time())
    future_exp = now_sec + (180 * 86400)
    cleaned = []
    for c in raw_list:
        if not isinstance(c, dict) or not c.get("name") or c.get("value") is None:
            continue
        domain = str(c.get("domain", ".amazon.eg"))
        if "amazon.eg" not in domain:
            continue
        item = {
            "name": str(c["name"]),
            "value": str(c["value"]),
            "domain": domain,
            "path": c.get("path", "/"),
            "secure": bool(c.get("secure", True)),
            "httpOnly": bool(c.get("httpOnly", False)),
            "expires": future_exp
        }
        ss = str(c.get("sameSite", "")).lower()
        if ss == "strict":
            item["sameSite"] = "Strict"
        elif ss == "lax":
            item["sameSite"] = "Lax"
        elif ss in ("none", "no_restriction"):
            item["sameSite"] = "None"
            item["secure"] = True
        cleaned.append(item)
    return cleaned


SEEN_PRODS = set()
AREA_INFO = {}

def check_area(page):
    """Read the delivery location shown by amazon.eg and print only a safe label (logs are public)."""
    global AREA_INFO
    txt = ""
    try:
        txt = page.evaluate(
            "() => { const s = ['#glow-ingress-block','#nav-global-location-slot','#nav-global-location-popover-link','[id*=glow-ingress]','[data-csa-c-content-id*=location]']; "
            "for (const q of s) { const e = document.querySelector(q); if (e && e.innerText && e.innerText.trim()) return e.innerText.trim(); } return ''; }"
        ) or ""
    except Exception:
        txt = ""
    low = txt.lower()
    if any(k in low for k in ("alexandria", "الإسكندرية", "الاسكندرية", "اسكندرية", "إسكندرية", "alex", "el-raml", "el raml", "raml", "الرمل", "smouha", "سموحة", "montaza", "المنتزه", "mandara", "المندرة", "sidi gaber", "سيدي جابر", "san stefano", "سان ستيفانو", "miami", "ميامي", "agami", "العجمي", "borg el arab", "برج العرب", "sporting", "سبورتنج", "gleem", "جليم", "stanley", "ستانلي", "bolkly", "بولكلي", "roushdy", "رشدي", "ibrahimia", "الإبراهيمية", "camp caesar", "كامب شيزار", "maamoura", "المعمورة", "mansheya", "المنشية", "attarin", "العطارين", "moharam bek", "محرم بك", "karmouz", "كرموز", "labban", "اللبان", "amreya", "العامرية", "abu qir", "أبو قير", "ابو قير")):
        bucket = "ALEXANDRIA"
    elif any(k in low for k in ("cairo", "القاهرة", "giza", "الجيزة", "maadi", "المعادي")):
        bucket = "CAIRO_OR_GIZA"
    elif txt:
        bucket = "OTHER"
    else:
        bucket = "NOT_FOUND"
    AREA_INFO = {"bucket": bucket}
    import re as _re
    _safe = _re.sub(r"(?i)mohamed|muhammed|mohammed|kamal|محمد|كمال", "<name>", txt)
    _safe = _re.sub(r"\d", "#", _safe).replace("\n", " | ")[:60]
    print(f"AREA CHECK [{SCAN_GROUP.upper()}]: {bucket} (header_len={len(txt)}, text={_safe})")

def warmup_session(page):
    try:
        page.goto("https://www.amazon.eg/?language=ar_AE", wait_until="domcontentloaded", timeout=30000)
        time.sleep(2.0)
    except Exception:
        pass


def discover_from_tez_hub(page, existing_targets):
    discovered = []
    known_nodes = set()
    known_urls = set()

    for _, u in existing_targets:
        known_urls.add(u)
        m = re.search(r"nodeId=(\d+)", u)
        if m:
            known_nodes.add(m.group(1))

    for hub_url in NOW_HUB_URLS:
        try:
            page.goto(hub_url, wait_until="domcontentloaded", timeout=25000)
            time.sleep(2.0)
            for _ in range(4):
                page.evaluate("window.scrollBy(0, 900)")
                time.sleep(0.5)

            raw_links = page.evaluate("""() => {
                const out = [];
                for (const a of document.querySelectorAll("a[href]")) {
                    const href = a.href || a.getAttribute("href") || "";
                    if (href.includes("/tez/browse/explore/category")) {
                        out.push({
                            href,
                            txt: (a.innerText || a.getAttribute("aria-label") || a.getAttribute("title") || "").trim()
                        });
                    }
                }
                const html = document.documentElement.innerHTML || "";
                const re = /\\/tez\\/browse\\/explore\\/category[^"'\\s<>)]*/g;
                let m;
                while ((m = re.exec(html)) !== null) {
                    out.push({ href: m[0], txt: "" });
                }
                return out;
            }""")

            for item in raw_links:
                href = (item.get("href") or "").replace("&amp;", "&").strip()
                if not href:
                    continue
                full_url = urllib.parse.urljoin("https://www.amazon.eg", href)
                parsed = urllib.parse.urlparse(full_url)
                qs = urllib.parse.parse_qs(parsed.query)
                node_id = (qs.get("nodeId") or [""])[0]
                qc = (qs.get("qcbrand") or [QC_BRAND])[0]
                title_q = (qs.get("title") or [""])[0]

                if not node_id or node_id in known_nodes:
                    continue

                clean_url = f"https://www.amazon.eg/tez/browse/explore/category?qcbrand={qc}&nodeId={node_id}"
                if clean_url in known_urls:
                    continue

                known_nodes.add(node_id)
                known_urls.add(clean_url)

                txt = re.sub(r"\s+", " ", item.get("txt") or "").strip()
                if not txt and title_q:
                    txt = urllib.parse.unquote_plus(title_q)
                label = txt[:35] if len(txt) >= 2 else f"قسم ناو ({node_id})"
                discovered.append((label, clean_url))
        except Exception:
            pass

    return discovered


EXTRACT_JS = r"""
() => {
    function arToEn(str) {
        if (!str) return "";
        const ar = "٠١٢٣٤٥٦٧٨٩", en = "0123456789";
        return str.replace(/[٠-٩]/g, d => en[ar.indexOf(d)]);
    }
    function cleanPriceText(str) {
        if (!str) return "";
        return arToEn(str)
            .replace(/,/g, "")
            .replace(/٬/g, "")
            .replace(/(\d)\s+\.(\d)/g, "$1.$2");
    }
    function extractNumbers(str) {
        const s = cleanPriceText(str);
        const matches = s.match(/\d+(?:\.\d+)?/g);
        return matches ? matches.map(Number).filter(v => v >= 2) : [];
    }
    function countCurrencies(str) {
        const m = arToEn(str || "").match(/(?:EGP|ج\.م\.?|جنيه)/gi);
        return m ? m.length : 0;
    }
    function hasCurrencyAndDigit(str) {
        const s = arToEn(str || "");
        return /(?:EGP|ج\.م\.?|جنيه)/i.test(s) && /\d/.test(s);
    }
    function isStrikeNode(node) {
        if (!node || node.nodeType !== 1) return false;
        if (["S", "DEL", "STRIKE"].includes(node.tagName)) return true;
        const cls = (typeof node.className === "string" ? node.className : "").toLowerCase();
        if (cls.includes("line-through") || cls.includes("a-text-price") || cls.includes("strike") || node.getAttribute("data-a-strike") === "true") {
            return true;
        }
        const style = window.getComputedStyle(node);
        const dec = (style.textDecorationLine || style.textDecoration || "").toLowerCase();
        return dec.includes("line-through");
    }

    const BADGE_RE = /(?:وفر|توفير|خصم|تخفيض|كوبون|قسيمة|أقل|توصيل|شحن|مجان|قسط|تقسيط|save|saving|off\b|discount|coupon|voucher|delivery|free|installment|%)/i;
    const UNIT_RE = /(?:\/|لكل)\s*(?:كجم|جم|جرام|لتر|مل|قطعة|حبة|عبوة|وحدة|kg|g\b|ml|l\b|count|pc|pack|unit)/i;

    function getAsinFromReact(rootEl) {
        const asinRe = /^B[0-9A-Z]{9}$/;
        const urlAsinRe = /(?:\/dp\/|\/gp\/product\/|\/product\/|asin[=:"'/]+)([B0-9][A-Z0-9]{9})/i;
        const nodes = [rootEl, ...Array.from(rootEl.querySelectorAll("*")).slice(0, 25)];

        for (const node of nodes) {
            if (!node) continue;
            if (node.attributes) {
                for (let i = 0; i < node.attributes.length; i++) {
                    const val = node.attributes[i].value || "";
                    if (asinRe.test(val)) return val;
                    const um = val.match(urlAsinRe);
                    if (um) return um[1];
                }
            }
            const keys = Object.keys(node);
            for (const k of keys) {
                if (k.startsWith("__reactProps$") || k.startsWith("__reactFiber$")) {
                    const rootObj = node[k];
                    const queue = [rootObj, rootObj && rootObj.memoizedProps, rootObj && rootObj.pendingProps, rootObj && rootObj.return && rootObj.return.memoizedProps];
                    const seen = new Set();
                    let steps = 0;

                    while (queue.length > 0 && steps < 80) {
                        const cur = queue.shift();
                        steps++;
                        if (!cur || typeof cur !== "object" || seen.has(cur)) continue;
                        if (cur instanceof Node || cur instanceof Window) continue;
                        seen.add(cur);

                        for (const [pk, pv] of Object.entries(cur)) {
                            if (typeof pv === "string") {
                                if (asinRe.test(pv)) return pv;
                                const m = pv.match(urlAsinRe);
                                if (m) return m[1];
                            } else if (pv && typeof pv === "object" && !pk.startsWith("_") && pk !== "children" && pk !== "stateNode" && pk !== "return" && pk !== "sibling") {
                                queue.push(pv);
                            }
                        }
                    }
                }
            }
        }
        return "";
    }

    const cardsMap = new Map();
    const imgs = Array.from(document.querySelectorAll("img[src*='media-amazon.com/images/I/']"));

    imgs.forEach(img => {
        if (img.width > 0 && (img.width < 40 || img.width > 550)) return;
        let el = img.parentElement;
        let bestCard = null;

        for (let i = 0; i < 9 && el && el !== document.body; i++) {
            const txt = arToEn(el.innerText || "");
            const hasCurrency = /(?:EGP|ج\.م|جنيه)/i.test(txt);
            const imgCount = el.querySelectorAll("img[src*='media-amazon.com/images/I/']").length;
            if (hasCurrency && imgCount === 1 && txt.length >= 10 && txt.length <= 900) {
                bestCard = el;
            }
            if (imgCount > 1) break;
            el = el.parentElement;
        }

        if (bestCard) {
            const linkEl = bestCard.querySelector("a[href]") || bestCard.closest("a[href]");
            const href = linkEl ? linkEl.href : "";
            const asinMatch = (href + " " + bestCard.innerHTML).match(/(?:\/dp\/|\/gp\/product\/|\/product\/|asin[=:"']+)([B0-9][A-Z0-9]{9})/i);
            let asin = asinMatch ? asinMatch[1] : "";
            if (!asin) {
                try { asin = getAsinFromReact(bestCard); } catch (e) {}
            }

            const imgUrl = img.src || "";
            const imgFile = (imgUrl.split("/I/")[1] || "").split("?")[0];
            const imgId = imgFile.split(".")[0];
            const prodId = asin ? asin : ("TEZ_" + (imgId || img.alt || "")).slice(0, 35);

            if (prodId && !cardsMap.has(prodId)) {
                const origNodes = [bestCard, ...Array.from(bestCard.querySelectorAll("*"))];
                const clone = bestCard.cloneNode(true);
                const cloneNodes = [clone, ...Array.from(clone.querySelectorAll("*"))];

                clone.querySelectorAll(".a-price-fraction").forEach(fr => {
                    if (fr.textContent && !fr.textContent.trim().startsWith(".")) {
                        fr.textContent = "." + fr.textContent.trim();
                    }
                });

                let oldPrices = [];

                origNodes.forEach((node, idx) => {
                    if (idx > 0 && isStrikeNode(node)) {
                        let hasStrikeParent = false;
                        let p = node.parentElement;
                        while (p && p !== bestCard) {
                            if (isStrikeNode(p)) {
                                hasStrikeParent = true;
                                break;
                            }
                            p = p.parentElement;
                        }
                        if (!hasStrikeParent) {
                            const offscreen = node.querySelector(".a-offscreen");
                            const rawStrike = cleanPriceText(offscreen ? offscreen.textContent : (node.innerText || ""));
                            if (!rawStrike.includes("%") && !UNIT_RE.test(rawStrike)) {
                                extractNumbers(rawStrike).forEach(v => {
                                    if (!oldPrices.includes(v)) oldPrices.push(v);
                                });
                            }
                        }
                        if (cloneNodes[idx]) cloneNodes[idx].remove();
                    }
                });

                cloneNodes.forEach((cNode, idx) => {
                    if (idx === 0 || !clone.contains(cNode)) return;
                    const t = cleanPriceText(cNode.innerText || "").trim();
                    if (t.length > 0 && t.length <= 25 && t.includes("%") && countCurrencies(t) === 0) {
                        cNode.remove();
                    }
                });

                cloneNodes.forEach((cNode, idx) => {
                    if (idx === 0 || !clone.contains(cNode)) return;
                    const t = cleanPriceText(cNode.innerText || "").trim();
                    if (t.length > 0 && t.length <= 48 && countCurrencies(t) <= 1) {
                        if (BADGE_RE.test(t) || UNIT_RE.test(t) || /^\s*-\s*(?:EGP|ج\.م|جنيه|\d)/i.test(t)) {
                            cNode.remove();
                        }
                    }
                });

                let currCandidates = [];
                cloneNodes.forEach((cNode, idx) => {
                    if (!clone.contains(cNode)) return;
                    const rawT = cNode.innerText || "";
                    if (!hasCurrencyAndDigit(rawT)) return;

                    const childHasBoth = Array.from(cNode.children).some(ch => hasCurrencyAndDigit(ch.innerText || ""));
                    if (childHasBoth) return;

                    let cleaned = cleanPriceText(rawT);
                    cleaned = cleaned.replace(/(?:وفر|توفير|خصم|تخفيض|save|saving|off)\s*[:\-]?\s*(?:EGP|ج\.م\.?|جنيه)?\s*\d+(?:\.\d+)?\s*(?:EGP|ج\.م\.?|جنيه)?/gi, " ");
                    cleaned = cleaned.replace(/(?:EGP|ج\.م\.?|جنيه)?\s*\d+(?:\.\d+)?\s*(?:EGP|ج\.م\.?|جنيه)?\s*(?:off\b|خصم|توفير|وفر)/gi, " ");
                    cleaned = cleaned.replace(/\([^)]*(?:\/|لكل)[^)]*\)/gi, " ");

                    if (BADGE_RE.test(cleaned) || UNIT_RE.test(cleaned)) return;

                    const fontSize = parseFloat(window.getComputedStyle(origNodes[idx]).fontSize) || 14;

                    let priceRegex;
                    if (cleaned.trim().length <= 22) {
                        priceRegex = /(?:EGP|ج\.م\.?|جنيه)\s*(\d+(?:\.\d+)?)|(\d+(?:\.\d+)?)\s*(?:EGP|ج\.م\.?|جنيه)/gi;
                    } else {
                        priceRegex = /(?:EGP|ج\.م\.?|جنيه)\s*(\d+(?:\.\d+)?)|(\d+(?:\.\d+)?)[ \t]*(?:ج\.م\.?|جنيه)/gi;
                    }

                    let m;
                    while ((m = priceRegex.exec(cleaned)) !== null) {
                        const val = parseFloat(m[1] || m[2]);
                        if (val && val >= 2) {
                            currCandidates.push({ val, fontSize });
                        }
                    }
                });

                currCandidates.sort((a, b) => b.fontSize - a.fontSize);
                const currPrices = [];
                currCandidates.forEach(c => {
                    if (!currPrices.includes(c.val)) currPrices.push(c.val);
                });

                let title = (img.alt && img.alt.trim().length > 6) ? img.alt.trim() : "";
                if (!title) {
                    const lines = (bestCard.innerText || "").split(/\r?\n/).map(l => l.trim()).filter(l => {
                        if (l.length < 6) return false;
                        return !/^(?:EGP|ج\.م|جنيه|\d+(\.\d+)?$|-?\d+%|خصم|وفر|إضافة|أضف|Add)/i.test(arToEn(l));
                    });
                    title = lines[0] || "منتج عرض Amazon Now";
                }

                cardsMap.set(prodId, {
                    prodId,
                    asin,
                    imgId,
                    imgUrl,
                    href,
                    title,
                    currPrices,
                    oldPrices
                });
            }
        }
    });

    return Array.from(cardsMap.values());
}
"""

SCROLL_JS = """
() => {
    window.scrollBy(0, 950);
    const candidates = Array.from(document.querySelectorAll("main, [role='main'], div"));
    for (const el of candidates) {
        if (el.scrollHeight > el.clientHeight + 300) {
            const st = window.getComputedStyle(el);
            if (st.overflowY === "auto" || st.overflowY === "scroll") {
                el.scrollBy(0, 950);
            }
        }
    }
    return document.body.scrollHeight;
}
"""

ASIN_VAL_RE = re.compile(r"^B[0-9A-Z]{9}$")
IMG_ID_RE = re.compile(r"/images/I/([A-Za-z0-9+%-]+?)(?:\._|\.)")


def walk_json_for_asins(obj, img_to_asin, title_to_asin):
    if isinstance(obj, dict):
        found_asins = []
        found_imgs = []
        found_titles = []

        for k, v in obj.items():
            kl = k.lower()
            if isinstance(v, str):
                if ASIN_VAL_RE.match(v) or (kl in ("asin", "productid", "id") and len(v) == 10 and v.startswith("B")):
                    found_asins.append(v)
                if "/images/I/" in v:
                    for im in IMG_ID_RE.finditer(v):
                        found_imgs.append(im.group(1).split(".")[0])
                if kl in ("title", "name", "producttitle", "alt", "displaystring") and len(v.strip()) > 6:
                    found_titles.append(v.strip())

        if len(found_asins) == 1:
            asin = found_asins[0]
            for img_id in found_imgs:
                img_to_asin[img_id] = asin
            for t in found_titles:
                title_to_asin[t[:40]] = asin

        for v in obj.values():
            if isinstance(v, (dict, list)):
                walk_json_for_asins(v, img_to_asin, title_to_asin)

    elif isinstance(obj, list):
        for item in obj:
            if isinstance(item, (dict, list)):
                walk_json_for_asins(item, img_to_asin, title_to_asin)


def resolve_direct_asin_by_search(context, title, img_id):
    search_page = context.new_page()
    found_asin = ""
    try:
        q = urllib.parse.quote_plus(title)
        search_page.goto(f"https://www.amazon.eg/s?k={q}", wait_until="domcontentloaded", timeout=18000)
        found_asin = search_page.evaluate(
            """(targetImgId) => {
                const cards = Array.from(document.querySelectorAll("div[data-asin]")).filter(d => /^B[0-9A-Z]{9}$/.test(d.getAttribute("data-asin") || ""));
                if (targetImgId) {
                    for (const c of cards) {
                        const img = c.querySelector("img[src*='/images/I/']");
                        if (img && img.src.includes(targetImgId)) {
                            return c.getAttribute("data-asin");
                        }
                    }
                }
                return cards.length > 0 ? cards[0].getAttribute("data-asin") : "";
            }""",
            img_id or ""
        )
    except Exception:
        pass
    finally:
        search_page.close()
    return found_asin


def split_targets_for_group(all_targets, group_name):
    groups = ("a", "b", "c")
    if group_name not in groups or len(all_targets) <= 3:
        return all_targets
    idx = groups.index(group_name)
    return all_targets[idx::len(groups)]


def main():
    sent_deals = load_and_clean_sent()
    sync_saved_settings(sent_deals)
    min_discount_percent = sent_deals.get("__CUSTOM_DISCOUNT__", DEFAULT_MIN_DISCOUNT)

    cookies = parse_playwright_cookies(AMAZON_COOKIES)
    if not cookies:
        print("⚠️ لم يتم العثور على AMAZON_COOKIES، تخطي فحص Amazon Now.")
        save_stats(
            {
                "group": SCAN_GROUP,
                "cats_done": 0,
                "cats_total": 0,
                "items": 0,
                "sent": 0,
                "max_disc": 0,
                "session_healthy": False,
            },
            sent_deals,
        )
        if SCAN_GROUP not in ("a", "b", "c"):
            send_round_summary(0, 0, 0, False, SCAN_GROUP)
        return

    start_ts = time.time()
    targets = list(NOW_TARGETS)
    targets.extend(get_custom_targets(sent_deals))

    round_total_items = 0
    round_total_sent = 0
    round_max_disc = 0
    round_session_ok = True
    idx = 0
    ordered_targets = []

    print(
        f"⚡ بدء جولة فحص Amazon Now [مجموعة: {SCAN_GROUP.upper()}] "
        f"(إجمالي أساسي/مضاف: {len(targets)} قسم | خصم فعلي {min_discount_percent}%+ | "
        f"تكرار حر للخصم {REPEAT_HIGH_DISCOUNT_MIN}%–100%)..."
    )

    with sync_playwright() as p:
        browser = p.chromium.launch(
            headless=True,
            args=["--disable-blink-features=AutomationControlled", "--no-sandbox"]
        )
        context = browser.new_context(
            user_agent="Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Mobile Safari/537.36",
            locale="ar-EG",
            viewport={"width": 412, "height": 915},
            extra_http_headers={"Accept-Language": "ar-EG,ar;q=0.9,en-US;q=0.8"}
        )
        context.add_cookies(cookies)
        page = context.new_page()
        page.add_init_script("Object.defineProperty(navigator, 'webdriver', {get: () => undefined})")

        no_repeat_asins = build_no_repeat_asins(page)
        warmup_session(page)
        check_area(page)

        combined_targets = list(targets)
        if AUTO_DISCOVER_EXTRA_LINKS:
            extra_links = discover_from_tez_hub(page, combined_targets)
            if extra_links:
                combined_targets.extend(extra_links)
                print(f"🔎 تم اكتشاف {len(extra_links)} قسم إضافي تلقائياً.")

        ordered_targets = split_targets_for_group(combined_targets, SCAN_GROUP)
        print(f"📦 نصيب مجموعة [{SCAN_GROUP.upper()}]: {len(ordered_targets)} قسم من أصل {len(combined_targets)}.")

        img_to_asin = {}
        title_to_asin = {}

        def on_response(resp):
            try:
                if resp.status == 200 and ("json" in resp.headers.get("content-type", "") or "tez" in resp.url):
                    data = resp.json()
                    walk_json_for_asins(data, img_to_asin, title_to_asin)
            except Exception:
                pass

        page.on("response", on_response)
        lost_conn_streak = 0

        while idx < len(ordered_targets):
            if time.time() - start_ts > MAX_RUN_SECONDS:
                print("\n⏱️ تم الوصول لحد وقت الجولة الآمن لحفظ الذاكرة.")
                break

            cat_name, url = ordered_targets[idx]
            print(f"\n[{idx + 1}/{len(ordered_targets)} | {SCAN_GROUP.upper()}] فحص قسم: {cat_name}...")
            try:
                resolved_url = resolve_short_target_url(page, url)
                if not resolved_url:
                    idx += 1
                    continue

                page.goto(resolved_url, wait_until="domcontentloaded", timeout=35000)
                time.sleep(2.2)

                page_title = page.title()
                body_txt = page.inner_text("body")

                if (
                    "amazon sign in" in page_title.lower()
                    or "تسجيل الدخول" in page_title
                    or "/ap/signin" in page.url
                ):
                    print("   🚨 صفحة تسجيل الدخول ظهرت - الكوكيز انتهت صلاحيتها فعلياً!")
                    round_session_ok = False
                    maybe_send_cookie_alert(sent_deals, "أمازون طلب تسجيل الدخول صراحةً (/ap/signin)")
                    break

                if "لقد فقدت الاتصال" in body_txt:
                    page.reload(wait_until="domcontentloaded", timeout=25000)
                    time.sleep(2.0)
                    body_txt = page.inner_text("body")
                    if "لقد فقدت الاتصال" in body_txt:
                        lost_conn_streak += 1
                        if lost_conn_streak >= 3:
                            round_session_ok = False
                            maybe_send_cookie_alert(sent_deals, "استمرار ظهور 'لقد فقدت الاتصال' في أقسام ناو")
                            break
                        idx += 1
                        continue

                lost_conn_streak = 0

                try:
                    next_json_list = page.evaluate(
                        """() => Array.from(document.querySelectorAll("script#__NEXT_DATA__, script[type='application/json']")).map(s => s.textContent)"""
                    )
                    for raw_j in next_json_list:
                        if raw_j:
                            try:
                                walk_json_for_asins(json.loads(raw_j), img_to_asin, title_to_asin)
                            except Exception:
                                pass
                except Exception:
                    pass

                last_count = 0
                last_height = 0
                stagnant = 0
                all_items = {}

                scroll_steps = 0
                for _ in range(MAX_SCROLL_STEPS):
                    scroll_steps += 1
                    items = page.evaluate(EXTRACT_JS)
                    for it in items:
                        all_items[it["prodId"]] = it

                    new_height = page.evaluate(SCROLL_JS)
                    page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
                    time.sleep(1.5)

                    items_after = page.evaluate(EXTRACT_JS)
                    for it in items_after:
                        all_items[it["prodId"]] = it

                    if len(all_items) == last_count and new_height == last_height:
                        stagnant += 1
                    else:
                        stagnant = 0

                    last_count = len(all_items)
                    last_height = new_height

                    target_stagnant = 2 if len(all_items) < 15 else 5
                    if stagnant >= target_stagnant and len(all_items) > 0:
                        break
                    if len(all_items) == 0 and scroll_steps >= 3:
                        break

                SEEN_PRODS.update(all_items.keys())
                print(f"   🔎 SCROLL [{SCAN_GROUP.upper()}] {cat_name[:30]}: items={len(all_items)} steps={scroll_steps}/{MAX_SCROLL_STEPS} cap_hit={'YES' if scroll_steps >= MAX_SCROLL_STEPS else 'no'} unique_so_far={len(SEEN_PRODS)}")
                if len(all_items) > 0:
                    sent_deals.pop("__COOKIE_ALERT_TS__", None)

                max_disc = 0
                sent_now_cnt = 0
                cached_skip_cnt = 0

                for prod_id, it in all_items.items():
                    curr_prices = it.get("currPrices") or []
                    old_prices = it.get("oldPrices") or []

                    if not curr_prices or not old_prices:
                        continue

                    curr_p = curr_prices[0]
                    old_p = max(old_prices)

                    if old_p <= curr_p or old_p > curr_p * 10:
                        continue

                    disc = round(((old_p - curr_p) / old_p) * 100)

                    if disc > max_disc:
                        max_disc = disc

                    if disc >= min_discount_percent:
                        img_id = it.get("imgId", "")
                        img_url = it.get("imgUrl", "")
                        title_str = it.get("title", "")
                        asin = (
                            it.get("asin")
                            or img_to_asin.get(img_id, "")
                            or title_to_asin.get(title_str[:40], "")
                        )

                        candidate_keys = build_product_keys(asin, prod_id, img_id, title_str)
                        is_excluded_from_repeat = (
                            (asin and asin.upper() in no_repeat_asins)
                            or (prod_id and prod_id.upper() in no_repeat_asins)
                            or any(kw.lower() in title_str.lower() for kw in NO_REPEAT_KEYWORDS if kw.strip())
                        )
                        is_high_repeat = (disc >= REPEAT_HIGH_DISCOUNT_MIN) and not is_excluded_from_repeat

                        if is_high_repeat:
                            should_send = True
                            is_significant_drop = False
                            prev_ref_p = None
                        else:
                            known_prev_prices = [
                                get_saved_price(sent_deals, k)
                                for k in candidate_keys
                                if isinstance(get_saved_price(sent_deals, k), (int, float)) and get_saved_price(sent_deals, k) > 0
                            ]
                            prev_ref_p = min(known_prev_prices) if known_prev_prices else None

                            if STRICT_NO_REPEAT:
                                if prev_ref_p is not None:
                                    cached_skip_cnt += 1
                                    continue
                                should_send = True
                                is_significant_drop = False
                            else:
                                is_significant_drop = (
                                    prev_ref_p is not None
                                    and curr_p <= prev_ref_p * (1.0 - EXTRA_DROP_THRESHOLD)
                                )
                                should_send = (prev_ref_p is None) or is_significant_drop

                        if should_send:
                            if not asin:
                                asin = resolve_direct_asin_by_search(context, title_str, img_id)
                                if asin:
                                    candidate_keys = build_product_keys(asin, prod_id, img_id, title_str)
                                    if asin.upper() in no_repeat_asins:
                                        is_excluded_from_repeat = True
                                        is_high_repeat = False
                                    if not is_high_repeat:
                                        extra_prev = [
                                            get_saved_price(sent_deals, k)
                                            for k in candidate_keys
                                            if isinstance(get_saved_price(sent_deals, k), (int, float)) and get_saved_price(sent_deals, k) > 0
                                        ]
                                        if extra_prev:
                                            min_p = min(extra_prev)
                                            if STRICT_NO_REPEAT or curr_p > min_p * (1.0 - EXTRA_DROP_THRESHOLD):
                                                cached_skip_cnt += 1
                                                continue

                            if asin:
                                final_link = f"https://www.amazon.eg/dp/{asin}"
                            elif it.get("href") and "/explore/category" not in it["href"] and "/s?" not in it["href"]:
                                final_link = it["href"]
                            else:
                                final_link = f"https://www.amazon.eg/s?k={urllib.parse.quote_plus(title_str)}"

                            saved_egp = round(old_p - curr_p, 2)
                            if not STRICT_NO_REPEAT and not is_high_repeat and is_significant_drop and prev_ref_p:
                                extra_drop_pct = round(((prev_ref_p - curr_p) / prev_ref_p) * 100)
                                header_line = f"📉 هبوط سعر إضافي ({extra_drop_pct}% أرخص) | خصم {disc}%!"
                                drop_note = f"\n🔻 أقل من آخر تنبيه ({prev_ref_p} EGP)"
                            else:
                                repeat_tag = " 🔁" if is_high_repeat else ""
                                header_line = f"⚡ لقطة Amazon Now بخصم فعلي {disc}%!{repeat_tag}"
                                drop_note = ""

                            caption = (
                                f"{header_line}\n"
                                f"🏷️ القسم: {cat_name}\n\n"
                                f"📦 {title_str}\n"
                                f"💰 السعر الجديد: {curr_p} EGP\n"
                                f"❌ السعر القديم: {old_p} EGP (وفرت {saved_egp} ج){drop_note}"
                            )

                            buttons = []
                            first_row = []
                            if asin:
                                add_cart_url = f"https://www.amazon.eg/gp/aws/cart/add.html?ASIN.1={asin}&Quantity.1=1"
                                first_row.append({"text": "🛒 أضف للسلة فوراً", "url": add_cart_url})
                            first_row.append({"text": "📦 صفحة المنتج", "url": final_link})
                            buttons.append(first_row)
                            buttons.append([{"text": f"⚡ قسم {cat_name}", "url": resolved_url}])

                            if send_telegram_deal(caption, img_url=img_url, buttons=buttons):
                                record_deal_keys(sent_deals, candidate_keys, curr_p)
                                sent_now_cnt += 1
                                time.sleep(0.4)
                        else:
                            cached_skip_cnt += 1

                round_total_items += len(all_items)
                round_total_sent += sent_now_cnt
                if max_disc > round_max_disc:
                    round_max_disc = max_disc

                print(f"   📊 فُحص {len(all_items)} منتج | أعلى خصم: {max_disc}% | أُرسل: {sent_now_cnt} | بالذاكرة: {cached_skip_cnt}")

            except BaseException as e:
                print(f"   ❌ خطأ أثناء فحص {cat_name}: {e}")

            idx += 1

        browser.close()

    print(f"\n🏁 انتهت مجموعة [{SCAN_GROUP.upper()}] بعد فحص {idx} من أصل {len(ordered_targets)} قسم.")
    save_stats(
        {
            "group": SCAN_GROUP,
            "cats_done": idx,
            "cats_total": len(ordered_targets),
            "items": round_total_items,
            "sent": round_total_sent,
            "max_disc": round_max_disc,
            "session_healthy": round_session_ok,
        },
        sent_deals,
    )
    if SCAN_GROUP not in ("a", "b", "c"):
        send_round_summary(round_total_items, round_total_sent, round_max_disc, round_session_ok, SCAN_GROUP)


if __name__ == "__main__":
    main()
