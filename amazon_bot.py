import os
import re
import sys
import json
import time
import asyncio
import urllib.parse
import requests
from playwright.async_api import async_playwright
from aiogram import Bot, Dispatcher, F
from aiogram.filters import CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import (
    Message,
    CallbackQuery,
    ReplyKeyboardMarkup,
    KeyboardButton,
    InlineKeyboardMarkup,
    InlineKeyboardButton,
)

# ================= الإعدادات الأساسية =================
TELEGRAM_TOKEN = (os.environ.get("AMAZON_TELEGRAM_TOKEN") or os.environ.get("TELEGRAM_TOKEN") or "").strip()
ADMIN_CHAT_ID = (os.environ.get("AMAZON_CHAT_ID") or os.environ.get("CHAT_ID") or "").strip()
ASSOCIATE_TAG = (os.environ.get("AMAZON_ASSOCIATE_TAG") or "Shopping0ec0-21").strip()
WEBHOOK_URL = (os.environ.get("TELEGRAM_WEBHOOK_URL") or "").strip()

CONFIG_FILE = "amazon_config.json"
STATE_FILE = "sent_amazon.json"
CACHE_TTL_DAYS = 14
MAX_REALISTIC_DISCOUNT = 100
REPEAT_OVERRIDE_DISCOUNT = 66  # لا يُعاد إرسال نفس المنتج إلا لو نزل عليه خصم أكبر من 66% بسعر أقل
AUTO_SCAN_INTERVAL_MINUTES = 60

MAX_PAGES_PER_URL = 60
CONCURRENT_TABS = 4
DEFAULT_MIN_DISCOUNT = 25

CUSTOM_USER_URLS = [
    {"name": "شاشات", "url": "https://link.amazon/B0c1BR1wO", "min_discount": 25},
    {"name": "ثلاجات", "url": "https://link.amazon/B0fxlImv0", "min_discount": 30},
    {"name": "غسالات", "url": "https://link.amazon/B0hXSBX0G", "min_discount": 20},
    {"name": "مكبرات صوت", "url": "https://link.amazon/B03CdZCDW", "min_discount": 25},
    {"name": "موبايلات", "url": "https://link.amazon/B05uFAzc6", "min_discount": 20},
    {"name": "لاب توب", "url": "https://link.amazon/B0hKILTov", "min_discount": 30},
    {"name": "تابلت", "url": "https://link.amazon/B06lO68Dp", "min_discount": 25},
    {"name": "تكييفات", "url": "https://link.amazon/B0ht3imid", "min_discount": 20},
    {"name": "كوتشيات", "url": "https://link.amazon/B0crYoRKw", "min_discount": 35},
    {"name": "طاسات", "url": "https://link.amazon/B01zTOYQz", "min_discount": 35},
    {"name": "عطور", "url": "https://link.amazon/B0gjqDl6V", "min_discount": 50},
]

scan_lock = asyncio.Lock()


# ================= إدارة الإعدادات والكاش =================
def load_config() -> dict:
    preset_map = {item["url"]: item for item in CUSTOM_USER_URLS}
    if os.path.exists(CONFIG_FILE):
        try:
            with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
                if isinstance(data, dict):
                    data.setdefault("min_discount", DEFAULT_MIN_DISCOUNT)
                    data["max_pages"] = MAX_PAGES_PER_URL
                    urls = data.get("urls") or []
                    if not urls or len(urls) >= 25 or any("blackfriday" in u.get("url", "") for u in urls):
                        data["urls"] = [dict(x) for x in CUSTOM_USER_URLS]
                        save_config(data)
                        return data

                    updated = False
                    existing_links = set()
                    for u in urls:
                        link = u.get("url", "").strip()
                        existing_links.add(link)
                        if link in preset_map:
                            target_preset = preset_map[link]
                            if u.get("name") != target_preset["name"]:
                                u["name"] = target_preset["name"]
                                updated = True
                            if u.get("min_discount") != target_preset["min_discount"]:
                                u["min_discount"] = target_preset["min_discount"]
                                updated = True

                    for item in CUSTOM_USER_URLS:
                        if item["url"] not in existing_links:
                            urls.append(dict(item))
                            updated = True

                    if updated:
                        data["urls"] = urls
                        save_config(data)
                    return data
        except Exception:
            pass
    cfg = {
        "min_discount": DEFAULT_MIN_DISCOUNT,
        "max_pages": MAX_PAGES_PER_URL,
        "urls": [dict(x) for x in CUSTOM_USER_URLS],
    }
    save_config(cfg)
    return cfg


def save_config(cfg: dict):
    with open(CONFIG_FILE, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)


def load_sent() -> dict:
    now = int(time.time())
    cutoff = now - (CACHE_TTL_DAYS * 86400)
    if not os.path.exists(STATE_FILE):
        return {}
    try:
        with open(STATE_FILE, "r", encoding="utf-8") as f:
            raw = json.load(f)
        if not isinstance(raw, dict):
            return {}
        return {k: v for k, v in raw.items() if isinstance(v, dict) and v.get("ts", 0) >= cutoff}
    except Exception:
        return {}


def save_sent(data: dict):
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


# ================= حالات الإدخال (FSM) =================
class AdminStates(StatesGroup):
    waiting_custom_discount = State()
    waiting_new_url = State()
    waiting_url_name = State()


# ================= لوحات المفاتيح والأزرار الثابتة =================
def main_keyboard() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="🎯 نسبة الخصم"), KeyboardButton(text="➕ إضافة لينك / قسم")],
            [KeyboardButton(text="📋 الروابط المضافة"), KeyboardButton(text="🚀 فحص العروض الآن")],
            [KeyboardButton(text="📊 حالة الرادار"), KeyboardButton(text="🗑️ مسح الكاش")],
        ],
        resize_keyboard=True,
        is_persistent=True,
    )


def discount_inline_keyboard(current_disc: int) -> InlineKeyboardMarkup:
    presets = [20, 25, 30, 35, 40, 50]
    row1 = [
        InlineKeyboardButton(
            text=f"{'✅ ' if p == current_disc else ''}{p}%",
            callback_data=f"set_disc:{p}",
        )
        for p in presets[:3]
    ]
    row2 = [
        InlineKeyboardButton(
            text=f"{'✅ ' if p == current_disc else ''}{p}%",
            callback_data=f"set_disc:{p}",
        )
        for p in presets[3:]
    ]
    row3 = [InlineKeyboardButton(text="✏️ كتابة رقم مخصص", callback_data="custom_disc")]
    return InlineKeyboardMarkup(inline_keyboard=[row1, row2, row3])


# ================= استخراج المنتجات والخصومات + قراءة إجمالي الصفحات =================
EXTRACT_AMAZON_JS = r"""
() => {
    function arToEn(str) {
        if (!str) return "";
        const ar = "٠١٢٣٤٥٦٧٨٩", en = "0123456789";
        return str.replace(/[٠-٩]/g, d => en[ar.indexOf(d)]);
    }
    function parsePrice(str) {
        if (!str) return 0;
        const clean = arToEn(str).replace(/,/g, "").replace(/٬/g, "");
        const m = clean.match(/\d+(?:\.\d+)?/);
        if (!m) return 0;
        const val = parseFloat(m[0]);
        return (val >= 1 && val <= 350000) ? val : 0;
    }

    const results = new Map();
    const searchCards = Array.from(document.querySelectorAll("div[data-component-type='s-search-result'][data-asin]"));

    searchCards.forEach(card => {
        const asin = (card.getAttribute("data-asin") || "").trim().toUpperCase();
        if (!asin || asin.length !== 10) return;

        const cardText = arToEn((card.innerText || "").replace(/\s+/g, " "));
        if (!/(?:جنيه|ج\.م|EGP)/i.test(cardText)) return;

        // 1. السعر الحالي
        let currPrice = 0;
        const currNodes = Array.from(card.querySelectorAll(".a-price:not([data-a-strike='true']):not(.a-text-price) .a-offscreen"));
        for (const pn of currNodes) {
            const pTxt = arToEn((pn.parentElement && pn.parentElement.parentElement ? pn.parentElement.parentElement.innerText : "") || "");
            if (/\/(?:كجم|لتر|قطعة|شهر|قسط|kg|ml|unit|month)|max\s*EGP|Covered\s*Cards/i.test(pTxt)) continue;
            const val = parsePrice(pn.textContent);
            if (val > 0) { currPrice = val; break; }
        }
        if (currPrice <= 0) return;

        // 2. السعر القديم المشطوب
        let oldPrice = 0;
        const strikeNodes = Array.from(card.querySelectorAll(
            ".a-price[data-a-strike='true'] .a-offscreen, .a-text-price .a-offscreen, s, del"
        ));
        for (const sn of strikeNodes) {
            const val = parsePrice(sn.textContent);
            if (val > currPrice && val <= currPrice * 15) { oldPrice = val; break; }
        }

        if (oldPrice <= currPrice) {
            const listMatch = cardText.match(/(?:List|Was|سعر القائمة|السعر السابق)[:\s]*(?:EGP|جنيه|ج\.م)?\s*(\d[\d,]*(?:\.\d+)?)/i);
            if (listMatch) {
                const val = parsePrice(listMatch[1]);
                if (val > currPrice && val <= currPrice * 15) oldPrice = val;
            }
        }

        // 3. شارة الخصم الصريحة إن وجدت
        const cleanTextNoBank = cardText.replace(/\d{1,2}%\s*max\s*EGP[^.]*/gi, "");
        const badgeMatch = cleanTextNoBank.match(/(?:خصم\s*%?\s*(\d{1,3})\s*%?|(\d{1,3})\s*%\s*(?:off|خصم)|-\s*(\d{1,3})\s*%)/i);
        const badgePct = badgeMatch ? parseInt(badgeMatch[1] || badgeMatch[2] || badgeMatch[3], 10) : 0;

        if (oldPrice <= currPrice && badgePct >= 10 && badgePct <= 100) {
            oldPrice = badgePct < 100 ? Math.round(currPrice / (1 - (badgePct / 100))) : currPrice;
        }
        if (oldPrice <= currPrice) return;

        const calcPct = Math.round(((oldPrice - currPrice) / oldPrice) * 100);
        const finalPct = calcPct > 0 ? calcPct : badgePct;
        if (finalPct < 5 || finalPct > 100) return;

        const isWhiteFriday = /White\s*Friday|الجمعة\s*البيضاء|Limited\s*time\s*deal|عرض\s*لفترة\s*محدودة/i.test(cardText);

        const img = card.querySelector("img.s-image");
        const h2 = card.querySelector("h2");
        const title = (h2 ? h2.innerText : (img ? img.alt : "")).replace(/\s+/g, " ").trim();
        if (title.length < 5) return;

        results.set(asin, {
            asin: asin,
            title: title,
            currPrice: currPrice,
            oldPrice: oldPrice,
            discountPct: finalPct,
            isDealBadge: isWhiteFriday,
            imgUrl: img ? (img.src || "") : ""
        });
    });

    // استخراج رقم آخر صفحة ظاهر في شريط الترقيم (مثل 1, 2, 3 ... 12)
    let maxPageDetected = 1;
    const pagItems = Array.from(document.querySelectorAll(".s-pagination-item, .a-pagination li, span.s-pagination-disabled"));
    pagItems.forEach(el => {
        const numTxt = arToEn((el.innerText || "").trim());
        if (/^\d+$/.test(numTxt)) {
            const n = parseInt(numTxt, 10);
            if (n > maxPageDetected && n <= 200) maxPageDetected = n;
        }
    });

    return {
        rawCardsCount: searchCards.length,
        maxPageDetected: maxPageDetected,
        items: Array.from(results.values())
    };
}
"""


def send_telegram_deal(caption: str, img_url: str = "", buttons=None) -> bool:
    if not TELEGRAM_TOKEN or not ADMIN_CHAT_ID:
        return False

    photo_api = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendPhoto"
    msg_api = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendMessage"
    reply_markup = {"inline_keyboard": buttons} if buttons else None

    sent_ok = False
    for cid in [c.strip() for c in ADMIN_CHAT_ID.split(",") if c.strip()]:
        delivered = False
        if img_url and img_url.startswith("http"):
            try:
                payload = {
                    "chat_id": cid,
                    "photo": img_url,
                    "caption": caption[:1020],
                    "parse_mode": "Markdown",
                }
                if reply_markup:
                    payload["reply_markup"] = reply_markup
                r = requests.post(photo_api, json=payload, timeout=15)
                if r.status_code == 200:
                    delivered, sent_ok = True, True
            except Exception:
                pass

        if not delivered:
            try:
                payload = {
                    "chat_id": cid,
                    "text": caption,
                    "parse_mode": "Markdown",
                    "disable_web_page_preview": False,
                }
                if reply_markup:
                    payload["reply_markup"] = reply_markup
                r = requests.post(msg_api, json=payload, timeout=15)
                if r.status_code == 200:
                    sent_ok = True
            except Exception:
                pass
    return sent_ok


def send_telegram_summary(text: str, buttons=None):
    if not TELEGRAM_TOKEN or not ADMIN_CHAT_ID:
        return
    msg_api = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendMessage"
    reply_markup = {"inline_keyboard": buttons} if buttons else None
    for cid in [c.strip() for c in ADMIN_CHAT_ID.split(",") if c.strip()]:
        try:
            payload = {
                "chat_id": cid,
                "text": text,
                "parse_mode": "Markdown",
                "disable_web_page_preview": True,
            }
            if reply_markup:
                payload["reply_markup"] = reply_markup
            requests.post(msg_api, json=payload, timeout=15)
        except Exception:
            pass


async def dispatch_items(items: list, sec_name: str, min_disc: int, shared: dict) -> int:
    sent_count = 0
    for it in items:
        asin = it["asin"]
        curr_p = it["currPrice"]
        old_p = it["oldPrice"]
        disc = it["discountPct"]

        # تسجيل أكبر خصم تم رصده في الدورة بالكامل
        if disc > shared["max_discount_seen"]:
            shared["max_discount_seen"] = disc
            shared["best_deal_item"] = {
                "asin": asin,
                "title": it["title"],
                "curr_p": curr_p,
                "old_p": old_p,
                "disc": disc,
                "section": sec_name,
            }

        if not (min_disc <= disc <= MAX_REALISTIC_DISCOUNT):
            continue
        if asin in shared["sent_in_run"]:
            continue

        # قاعدة منع التكرار: لا يتكرر المنتج نهائياً إلا إذا كان الخصم الحالي > 66% والسعر أقل من السابق
        prev = shared["sent_deals"].get(asin)
        is_mega_drop_repeat = False
        if prev:
            prev_price = prev.get("price", 0)
            if not (disc > REPEAT_OVERRIDE_DISCOUNT and curr_p < prev_price):
                continue
            is_mega_drop_repeat = True

        shared["sent_in_run"].add(asin)
        saved_egp = round(old_p - curr_p, 2)
        aff_url = f"https://www.amazon.eg/dp/{asin}?tag={ASSOCIATE_TAG}"
        safe_title = it["title"].replace("`", "'")
        deal_tag = " | 🏷️ White Friday Deal" if it.get("isDealBadge") else ""

        if is_mega_drop_repeat:
            header = f"💥 انهيار سعر جديد (خصم عملاق {disc}% فوق 66%)! 🔥"
        elif disc > REPEAT_OVERRIDE_DISCOUNT:
            header = f"🚨 تصفية حقيقية على أمازون مصر بخصم {disc}%! 🔥"
        else:
            header = f"🟠 لقطة مؤكدة على أمازون مصر بخصم {disc}%!"

        caption = (
            f"{header}\n"
            f"📂 القسم: {sec_name} (حد القسم: {min_disc}%+){deal_tag}\n\n"
            f"📦 `{safe_title}`\n"
            f"💰 السعر الحالي: **{curr_p:g} ج.م**\n"
            f"❌ السعر القديم: {old_p:g} ج.م (وفرت {saved_egp:g} ج)\n"
            f"🆔 ASIN: `{asin}`"
        )
        buttons = [[{"text": "🛍️ اشترِ الآن من أمازون مصر", "url": aff_url}]]

        if send_telegram_deal(caption, img_url=it.get("imgUrl", ""), buttons=buttons):
            shared["sent_deals"][asin] = {"price": curr_p, "disc": disc, "ts": shared["now_ts"]}
            sent_count += 1
            shared["total_sent"] += 1
            print(f"   ✅ أُرسل [{sec_name} | {disc}%]: {it['title'][:45]} ({curr_p} ج)")
            await asyncio.sleep(0.5)
    return sent_count


async def scan_category_worker(context, sem, sec_name: str, raw_url: str, max_pages: int, min_disc: int, shared: dict):
    async with sem:
        page = await context.new_page()
        await page.add_init_script("Object.defineProperty(navigator, 'webdriver', {get: () => undefined})")

        actual_pages_scanned = 0
        cat_found = 0
        cat_sent = 0
        known_last_page = 1

        try:
            await page.goto(raw_url, wait_until="domcontentloaded", timeout=45000, referer="https://www.amazon.eg/")
            await asyncio.sleep(2.5)

            continue_btn = page.locator(
                "button:has-text('Continue shopping'), a:has-text('Continue shopping'), "
                "button:has-text('متابعة التسوق'), a:has-text('متابعة التسوق')"
            )
            if await continue_btn.count() > 0:
                await continue_btn.first.click()
                await asyncio.sleep(2.2)

            print(f"🔗 [{sec_name} | حد {min_disc}%+] تم فتح الرابط -> {page.url[:75]}...")

            pg = 1
            while pg <= max_pages:
                try:
                    body_text = await page.inner_text("body")
                    if "Type the characters you see in this image" in body_text or "اكتب الأحرف التي تراها" in body_text:
                        print(f"⚠️ CAPTCHA في {sec_name} [ص{pg}] — الانتقال للقسم التالي.")
                        break

                    if "لا توجد نتائج" in body_text or "No results for" in body_text:
                        break

                    try:
                        await page.wait_for_selector("div[data-component-type='s-search-result'][data-asin]", timeout=10000)
                    except Exception:
                        pass

                    # تمرير تدريجي لأسفل الصفحة لتحميل كل الكروت وشريط الترقيم بالكامل
                    await page.evaluate("window.scrollTo(0, document.body.scrollHeight / 2)")
                    await asyncio.sleep(0.5)
                    await page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
                    await asyncio.sleep(0.8)

                    eval_res = await page.evaluate(EXTRACT_AMAZON_JS)
                    items = eval_res.get("items", [])
                    raw_cnt = eval_res.get("rawCardsCount", 0)
                    detected_max = int(eval_res.get("maxPageDetected", 1))

                    if detected_max > known_last_page:
                        known_last_page = min(detected_max, max_pages)

                    if raw_cnt == 0:
                        break

                    actual_pages_scanned += 1
                    shared["total_pages_scanned"] += 1
                    shared["total_scanned_items"] += raw_cnt
                    cat_found += len(items)
                    shared["total_found"] += len(items)
                    cat_sent += await dispatch_items(items, sec_name, min_disc, shared)

                    # البحث عن زرار "التالي / Next" الحقيقي والضغط عليه داخل نفس الصفحة
                    next_btn = page.locator(
                        "a.s-pagination-next:not(.s-pagination-disabled), "
                        "li.a-last:not(.a-disabled) a, "
                        "a[aria-label*='Next'], a[aria-label*='التالي']"
                    )
                    if await next_btn.count() == 0:
                        break

                    first_asin_before = items[0]["asin"] if items else ""
                    await next_btn.first.scroll_into_view_if_needed()
                    await asyncio.sleep(0.4)
                    await next_btn.first.click()
                    await asyncio.sleep(2.2)

                    # التأكد أن الصفحة الجديدة حملت كروت مختلفة عن الصفحة السابقة
                    for _ in range(5):
                        new_first = await page.evaluate(
                            "() => (document.querySelector(\"div[data-component-type='s-search-result'][data-asin]\") || {}).getAttribute?.('data-asin') || ''"
                        )
                        if new_first and new_first != first_asin_before:
                            break
                        await asyncio.sleep(0.7)

                    pg += 1
                except Exception as e:
                    print(f"❌ خطأ في {sec_name} [ص{pg}]: {e}")
                    break
        finally:
            await page.close()
            print(f"📂 {sec_name:<18} (حد {min_disc}%+) | صفحات: {actual_pages_scanned}/{known_last_page:<2} | مخفض مؤكد: {cat_found:<3} | أُرسل: {cat_sent}")


async def run_amazon_scan(notify_summary: bool = True) -> dict:
    if scan_lock.locked():
        return {"status": "busy", "found": 0, "sent": 0}

    async with scan_lock:
        start_t = time.time()
        cfg = load_config()
        global_min_disc = int(cfg.get("min_discount", DEFAULT_MIN_DISCOUNT))
        max_pages = int(cfg.get("max_pages", MAX_PAGES_PER_URL))
        urls = cfg.get("urls", [])
        sent_deals = load_sent()

        if not urls:
            return {"status": "empty_urls", "found": 0, "sent": 0}

        print(f"⚡ بدء فحص روابطك المخصصة على أمازون مصر (نسب مخصصة لكل قسم | عدد الروابط: {len(urls)})")

        shared = {
            "sent_deals": sent_deals,
            "sent_in_run": set(),
            "now_ts": int(time.time()),
            "total_pages_scanned": 0,
            "total_scanned_items": 0,
            "total_found": 0,
            "total_sent": 0,
            "max_discount_seen": 0,
            "best_deal_item": None,
        }

        async with async_playwright() as p:
            browser = await p.chromium.launch(
                headless=True,
                args=["--disable-blink-features=AutomationControlled", "--no-sandbox", "--disable-dev-shm-usage"],
            )
            context = await browser.new_context(
                user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
                locale="ar-EG",
                viewport={"width": 1366, "height": 900},
                extra_http_headers={
                    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
                    "Accept-Language": "ar-EG,ar;q=0.9,en-US;q=0.8",
                    "Upgrade-Insecure-Requests": "1",
                },
            )
            await context.route(
                "**/*",
                lambda route: route.abort()
                if route.request.resource_type in ("media", "font")
                else route.continue_(),
            )

            init_page = await context.new_page()
            await init_page.add_init_script("Object.defineProperty(navigator, 'webdriver', {get: () => undefined})")
            try:
                await init_page.goto("https://www.amazon.eg/", wait_until="domcontentloaded", timeout=35000)
                await asyncio.sleep(2.5)
                continue_btn = init_page.locator(
                    "button:has-text('Continue shopping'), a:has-text('Continue shopping'), "
                    "button:has-text('متابعة التسوق'), a:has-text('متابعة التسوق')"
                )
                if await continue_btn.count() > 0:
                    await continue_btn.first.click()
                    await asyncio.sleep(2.0)
                print(f"🏠 تم فتح الرئيسية: {(await init_page.title())[:45]}")
            except Exception as e:
                print(f"⚠️ تنبيه في الرئيسية: {e}")
            finally:
                await init_page.close()

            sem = asyncio.Semaphore(CONCURRENT_TABS)
            tasks = [
                scan_category_worker(
                    context,
                    sem,
                    entry["name"],
                    entry["url"],
                    max_pages,
                    int(entry.get("min_discount", global_min_disc)),
                    shared,
                )
                for entry in urls if entry.get("url")
            ]
            await asyncio.gather(*tasks)
            await browser.close()

        save_sent(sent_deals)
        elapsed = round(time.time() - start_t, 1)
        max_disc = shared["max_discount_seen"]
        best = shared["best_deal_item"]

        print(
            f"\n🏁 اكتمل المسح في {elapsed} ثانية! | صفحات: {shared['total_pages_scanned']} | "
            f"منتجات: {shared['total_scanned_items']} | خصومات مؤكدة: {shared['total_found']} | "
            f"أُرسل: {shared['total_sent']} | أكبر خصم: {max_disc}%"
        )

        # إرسال تقرير ملخص الدورة على البوت في تليجرام
        if notify_summary:
            best_line = ""
            best_btn = None
            if best:
                best_title = best["title"][:55].replace("`", "'")
                best_line = (
                    f"\n🏆 **أكبر خصم في الدورة ({max_disc}%):**\n"
                    f"• `{best_title}` ({best['section']})\n"
                    f"• السعر: **{best['curr_p']:g} ج.م** بدلاً من {best['old_p']:g} ج.م"
                )
                best_btn = [[{"text": f"🔥 عرض أكبر خصم ({max_disc}%)", "url": f"https://www.amazon.eg/dp/{best['asin']}?tag={ASSOCIATE_TAG}"}]]

            summary_msg = (
                f"📊 **تقرير دورة الفحص — رادار أمازون مصر**\n\n"
                f"📄 الصفحات المفحوصة: **{shared['total_pages_scanned']} صفحة**\n"
                f"📦 المنتجات المفحوصة: **{shared['total_scanned_items']} منتج**\n"
                f"🏷️ خصومات مؤكدة مرصودة: **{shared['total_found']} منتج**\n"
                f"📨 عروض جديدة أُرسلت: **{shared['total_sent']} منتج** (حسب نسبة كل قسم)\n"
                f"🔥 أكبر خصم تم رصده: **{max_disc}%**\n"
                f"⏱️ مدة الفحص: **{elapsed} ثانية**"
                f"{best_line}"
            )
            send_telegram_summary(summary_msg, buttons=best_btn)

        return {
            "status": "done",
            "pages": shared["total_pages_scanned"],
            "scanned": shared["total_scanned_items"],
            "found": shared["total_found"],
            "sent": shared["total_sent"],
            "max_disc": max_disc,
            "min_disc": global_min_disc,
            "elapsed": elapsed,
        }


# ================= منطق البوت التفاعلي =================
bot = Bot(token=TELEGRAM_TOKEN)
dp = Dispatcher(storage=MemoryStorage())


def is_authorized(user_id: int) -> bool:
    if not ADMIN_CHAT_ID:
        return True
    allowed = [c.strip() for c in ADMIN_CHAT_ID.split(",") if c.strip()]
    return str(user_id) in allowed


@dp.message(CommandStart())
async def cmd_start(message: Message, state: FSMContext):
    if not is_authorized(message.from_user.id):
        return
    await state.clear()
    cfg = load_config()
    await message.answer(
        f"👋 أهلاً بيك في **لوحة تحكم رادار أمازون مصر**!\n\n"
        f"🎯 وضع الخصم: **نسبة مخصصة لكل قسم** (الافتراضي للأقسام الجديدة: {cfg['min_discount']}%)\n"
        f"🔁 إعادة النشر: ممنوعة إلا لو نزل خصم جديد **فوق {REPEAT_OVERRIDE_DISCOUNT}%**\n"
        f"📂 عدد الروابط المراقبة: **{len(cfg['urls'])} رابط**\n"
        f"🏷️ كود التسويق بالعمولة: `{ASSOCIATE_TAG}`\n\n"
        "استخدم الأزرار الثابتة بالأسفل للتحكم الكامل 👇",
        parse_mode="Markdown",
        reply_markup=main_keyboard(),
    )


@dp.message(F.text == "🎯 نسبة الخصم")
async def btn_discount(message: Message, state: FSMContext):
    if not is_authorized(message.from_user.id):
        return
    await state.clear()
    cfg = load_config()
    cur = cfg["min_discount"]
    await message.answer(
        f"🎯 **تعديل الحد الأدنى العام لنسبة الخصم**\n\n"
        f"النسبة العامة الحالية: **{cur}%** (كل قسم أساسي له نسبته الخاصة في الكود)\n"
        "اختر نسبة جاهزة من الأزرار أو اضغط (كتابة رقم مخصص):",
        parse_mode="Markdown",
        reply_markup=discount_inline_keyboard(cur),
    )


@dp.callback_query(F.data.startswith("set_disc:"))
async def cb_set_discount(callback: CallbackQuery, state: FSMContext):
    if not is_authorized(callback.from_user.id):
        return
    await state.clear()
    new_disc = int(callback.data.split(":")[1])
    cfg = load_config()
    cfg["min_discount"] = new_disc
    for u in cfg.get("urls", []):
        u["min_discount"] = new_disc
    save_config(cfg)
    await callback.answer(f"تم ضبط الخصم على {new_disc}% ✅")
    await callback.message.edit_text(
        f"✅ تم تحديث الحد الأدنى للخصم لجميع الأقسام إلى **{new_disc}% فأكثر**!",
        parse_mode="Markdown",
        reply_markup=discount_inline_keyboard(new_disc),
    )


@dp.callback_query(F.data == "custom_disc")
async def cb_custom_discount(callback: CallbackQuery, state: FSMContext):
    if not is_authorized(callback.from_user.id):
        return
    await state.set_state(AdminStates.waiting_custom_discount)
    await callback.answer()
    await callback.message.answer("✏️ اكتب رقم نسبة الخصم اللي عاوزها (من 10 إلى 100) — مثال: `35`", parse_mode="Markdown")


@dp.message(AdminStates.waiting_custom_discount)
async def process_custom_discount(message: Message, state: FSMContext):
    if not is_authorized(message.from_user.id):
        return
    txt = (message.text or "").strip()
    if not txt.isdigit() or not (10 <= int(txt) <= 100):
        await message.answer("⚠️ اكتب رقم صحيح بين 10 و 100 (أو اضغط أي زرار من القائمة للإلغاء).")
        return
    new_disc = int(txt)
    cfg = load_config()
    cfg["min_discount"] = new_disc
    for u in cfg.get("urls", []):
        u["min_discount"] = new_disc
    save_config(cfg)
    await state.clear()
    await message.answer(
        f"✅ تمام! تم ضبط الحد الأدنى للخصم على **{new_disc}% فأكثر**.",
        parse_mode="Markdown",
        reply_markup=main_keyboard(),
    )


@dp.message(F.text == "➕ إضافة لينك / قسم")
async def btn_add_url(message: Message, state: FSMContext):
    if not is_authorized(message.from_user.id):
        return
    await state.set_state(AdminStates.waiting_new_url)
    await message.answer(
        "🔗 **إضافة رابط جديد من أمازون مصر**\n\n"
        "ابعتلي الرابط (سواء `amazon.eg/...` أو `link.amazon/...`):",
        parse_mode="Markdown",
    )


@dp.message(AdminStates.waiting_new_url)
async def process_new_url(message: Message, state: FSMContext):
    if not is_authorized(message.from_user.id):
        return
    url = (message.text or "").strip()
    if not url.lower().startswith("http") or "amazon" not in url.lower():
        await message.answer("⚠️ ابعت رابط صحيح يبدأ بـ `https://...` خاص بأمازون.", parse_mode="Markdown")
        return
    if url.lower().startswith("https://"):
        url = "https://" + url[8:]
    elif url.lower().startswith("http://"):
        url = "http://" + url[7:]
    await state.update_data(new_url=url)
    await state.set_state(AdminStates.waiting_url_name)
    await message.answer("📝 اكتب اسم مختصر للقسم ده (مثال: `سماعات` أو `ساعات`):", parse_mode="Markdown")


@dp.message(AdminStates.waiting_url_name)
async def process_url_name(message: Message, state: FSMContext):
    if not is_authorized(message.from_user.id):
        return
    name = (message.text or "").strip()
    if len(name) < 2:
        await message.answer("⚠️ اكتب اسم واضح للقسم.")
        return
    data = await state.get_data()
    new_url = data.get("new_url")
    cfg = load_config()
    cfg["urls"].append({"name": name, "url": new_url, "min_discount": cfg["min_discount"]})
    save_config(cfg)
    await state.clear()
    await message.answer(
        f"✅ **تمت إضافة الرابط بنجاح!**\n\n"
        f"🏷️ الاسم: **{name}**\n"
        f"🎯 نسبة الخصم: **{cfg['min_discount']}%+**\n"
        f"🔗 الرابط: `{new_url}`",
        parse_mode="Markdown",
        reply_markup=main_keyboard(),
    )


@dp.message(F.text == "📋 الروابط المضافة")
async def btn_list_urls(message: Message, state: FSMContext):
    if not is_authorized(message.from_user.id):
        return
    await state.clear()
    cfg = load_config()
    urls = cfg.get("urls", [])
    if not urls:
        await message.answer("📭 مفيش أي روابط مضافة حالياً. اضغط **➕ إضافة لينك / قسم** لإضافة رابط.", parse_mode="Markdown")
        return

    lines = ["📋 **الروابط ونسب الخصم التي يراقبها الرادار حالياً:**\n"]
    buttons = []
    for idx, item in enumerate(urls):
        d_pct = item.get("min_discount", cfg["min_discount"])
        lines.append(f"{idx + 1}. **{item['name']}** — خصم **{d_pct}%+** (`{item['url']}`)")
        buttons.append([InlineKeyboardButton(text=f"🗑️ حذف: {item['name'][:25]}", callback_data=f"del_url:{idx}")])

    await message.answer(
        "\n".join(lines),
        parse_mode="Markdown",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons),
    )


@dp.callback_query(F.data.startswith("del_url:"))
async def cb_delete_url(callback: CallbackQuery):
    if not is_authorized(callback.from_user.id):
        return
    idx = int(callback.data.split(":")[1])
    cfg = load_config()
    urls = cfg.get("urls", [])
    if 0 <= idx < len(urls):
        removed = urls.pop(idx)
        save_config(cfg)
        await callback.answer(f"تم حذف {removed['name']} ✅")
        await callback.message.edit_text(f"🗑️ تم حذف القسم **{removed['name']}** بنجاح.", parse_mode="Markdown")
    else:
        await callback.answer("العنصر غير موجود بالفعل.")


@dp.message(F.text == "🗑️ مسح الكاش")
async def btn_clear_cache(message: Message, state: FSMContext):
    if not is_authorized(message.from_user.id):
        return
    await state.clear()
    save_sent({})
    await message.answer(
        "🧹 **تم مسح كاش العروض المرسلة بنجاح!**\n"
        "في الفحص القادم هيبعتلك كل العروض المطابقة من جديد.",
        parse_mode="Markdown",
        reply_markup=main_keyboard(),
    )


@dp.message(F.text == "🚀 فحص العروض الآن")
async def btn_scan_now(message: Message, state: FSMContext):
    if not is_authorized(message.from_user.id):
        return
    await state.clear()
    if scan_lock.locked():
        await message.answer("⏳ فيه عملية فحص شغالة حالياً، استنى ثواني وهتوصلك النتائج!")
        return

    status_msg = await message.answer("🔎 **بدأ فحص روابطك المخصصة الآن...**\nهيوصلك أي عرض مطابق لنسبة كل قسم فوراً.", parse_mode="Markdown")
    res = await run_amazon_scan(notify_summary=False)
    await status_msg.edit_text(
        f"📊 **تقرير دورة الفحص — رادار أمازون مصر**\n\n"
        f"📄 الصفحات المفحوصة: **{res.get('pages', 0)} صفحة**\n"
        f"📦 المنتجات المفحوصة: **{res.get('scanned', 0)} منتج**\n"
        f"🏷️ خصومات مؤكدة مرصودة: **{res['found']} منتج**\n"
        f"📨 عروض جديدة أُرسلت: **{res['sent']} منتج** (حسب نسبة كل قسم)\n"
        f"🔥 أكبر خصم تم رصده: **{res.get('max_disc', 0)}%**",
        parse_mode="Markdown",
    )


@dp.message(F.text == "📊 حالة الرادار")
async def btn_status(message: Message, state: FSMContext):
    if not is_authorized(message.from_user.id):
        return
    await state.clear()
    cfg = load_config()
    sent = load_sent()
    await message.answer(
        f"📊 **حالة رادار أمازون مصر:**\n\n"
        f"🎯 وضع الخصم: **مخصص لكل قسم** (الافتراضي العام: **{cfg['min_discount']}%**)\n"
        f"🔁 استثناء التكرار: خصم جديد **أكبر من {REPEAT_OVERRIDE_DISCOUNT}%**\n"
        f"📂 عدد الروابط المفعلة: **{len(cfg['urls'])}**\n"
        f"🗂️ العروض المحفوظة في الكاش: **{len(sent)}**\n"
        f"🏷️ Affiliate Tag: `{ASSOCIATE_TAG}`",
        parse_mode="Markdown",
        reply_markup=main_keyboard(),
    )


async def drain_pending_telegram_updates():
    try:
        if WEBHOOK_URL:
            await bot.delete_webhook(drop_pending_updates=False)
        updates = await bot.get_updates(timeout=3)
        for upd in updates:
            await dp.feed_update(bot, upd)
        if updates:
            await bot.get_updates(offset=updates[-1].update_id + 1, timeout=1)
            print(f"📥 تم تنفيذ {len(updates)} أمر/ضغطة زرار من تليجرام قبل الفحص.")
    except Exception as e:
        print(f"⚠️ تعذر قراءة التحديثات المعلقة: {e}")
    finally:
        if WEBHOOK_URL:
            await bot.set_webhook(WEBHOOK_URL, drop_pending_updates=False)


async def periodic_scanner():
    while True:
        await asyncio.sleep(AUTO_SCAN_INTERVAL_MINUTES * 60)
        print("⏰ بدء الفحص التلقائي الدوري...")
        await run_amazon_scan(notify_summary=True)


async def main():
    if not TELEGRAM_TOKEN:
        print("❌ خطأ: لم يتم العثور على AMAZON_TELEGRAM_TOKEN")
        return

    if "--once" in sys.argv:
        await drain_pending_telegram_updates()
        res = await run_amazon_scan(notify_summary=True)
        await bot.session.close()
        print(f"🏁 انتهى الفحص الفردي: {res}")
        return

    print("🤖 بوت رادار أمازون شغال بلوحة الأزرار الثابتة 24/7...")
    asyncio.create_task(periodic_scanner())
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
