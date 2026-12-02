import os
import re
import json
import time
import subprocess
import sys
import requests
from dotenv import load_dotenv

load_dotenv()

TOKEN = (os.environ.get("NOW_TELEGRAM_TOKEN") or os.environ.get("TELEGRAM_TOKEN") or "").strip()
CHAT_ID = (os.environ.get("NOW_CHAT_ID") or os.environ.get("CHAT_ID") or "").strip()
ALLOWED_CIDS = {c.strip() for c in CHAT_ID.split(",") if c.strip()}
SHARED_STATE_FILE = "sent_now.json"


def load_shared():
    if os.path.exists(SHARED_STATE_FILE):
        try:
            with open(SHARED_STATE_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
                if isinstance(data, dict):
                    return data
        except Exception:
            pass
    return {}


def save_shared(data):
    tmp = f"{SHARED_STATE_FILE}.tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(tmp, SHARED_STATE_FILE)

    for g in ("a", "b", "c"):
        gfile = f"sent_now_{g}.json"
        gdata = {}
        if os.path.exists(gfile):
            try:
                with open(gfile, "r", encoding="utf-8") as f:
                    gdata = json.load(f)
            except Exception:
                gdata = {}
        for mk in ("__CUSTOM_DISCOUNT__", "__CUSTOM_TARGETS__", "__LAST_TG_UPDATE_ID__"):
            if mk in data:
                gdata[mk] = data[mk]
            else:
                gdata.pop(mk, None)
        gtmp = f"{gfile}.tmp"
        with open(gtmp, "w", encoding="utf-8") as f:
            json.dump(gdata, f, ensure_ascii=False, indent=2)
        os.replace(gtmp, gfile)


def send_reply(cid, text):
    if not TOKEN:
        return
    try:
        requests.post(
            f"https://api.telegram.org/bot{TOKEN}/sendMessage",
            json={"chat_id": cid, "text": text, "disable_web_page_preview": True},
            timeout=15,
        )
    except Exception:
        pass


def handle_command(cid, text):
    msg = (text or "").strip()
    state = load_shared()

    if msg in ("/start", "/help", "مساعدة", "الأوامر"):
        send_reply(
            cid,
            "🤖 أوامر رادار Amazon Now:\n"
            "• `خصم 40` -> تغيير الحد الأدنى للخصم إلى 40%\n"
            "• `اضف اسم القسم | الرابط` -> إضافة قسم جديد للفحص\n"
            "• `الأقسام` -> عرض الأقسام المضافة\n"
            "• `حذف رقم` -> حذف قسم مضاف برقمه (مثال: `حذف 1`)\n"
            "• `الحالة` -> عرض الإعدادات وإحصائيات آخر جولة\n"
            "• `افحص الان` -> تشغيل جولة فورية لكل المجموعات"
        )
        return

    m_disc = re.match(r"^(?:/discount|خصم)\s+(\d{1,2})$", msg, re.IGNORECASE)
    if m_disc:
        val = int(m_disc.group(1))
        if 1 <= val <= 99:
            state["__CUSTOM_DISCOUNT__"] = val
            save_shared(state)
            send_reply(cid, f"✅ تم تحديث الحد الأدنى للخصم إلى {val}% وسيُطبق من الجولة القادمة.")
        else:
            send_reply(cid, "⚠️ أدخل نسبة بين 1 و 99.")
        return

    m_add = re.match(r"^(?:/add|اضف|أضف)\s+(.+?)\s*\|\s*(https?://\S+)$", msg, re.IGNORECASE)
    if m_add:
        name, url = m_add.group(1).strip(), m_add.group(2).strip()
        targets = state.get("__CUSTOM_TARGETS__", [])
        if not isinstance(targets, list):
            targets = []
        targets.append({"name": name, "url": url})
        state["__CUSTOM_TARGETS__"] = targets
        save_shared(state)
        send_reply(cid, f"✅ تم إضافة القسم:\n🏷️ {name}\n🔗 {url}")
        return

    if msg in ("/list", "الأقسام", "الاقسام"):
        targets = state.get("__CUSTOM_TARGETS__", [])
        if not targets:
            send_reply(cid, "📭 لا توجد أقسام مخصصة مضافة حالياً.")
        else:
            lines = [f"{i+1}. {t['name']}\n   {t['url']}" for i, t in enumerate(targets)]
            send_reply(cid, "📋 الأقسام المضافة:\n\n" + "\n".join(lines))
        return

    m_del = re.match(r"^(?:/del|حذف)\s+(\d+)$", msg, re.IGNORECASE)
    if m_del:
        idx = int(m_del.group(1)) - 1
        targets = state.get("__CUSTOM_TARGETS__", [])
        if isinstance(targets, list) and 0 <= idx < len(targets):
            removed = targets.pop(idx)
            state["__CUSTOM_TARGETS__"] = targets
            save_shared(state)
            send_reply(cid, f"🗑️ تم حذف القسم: {removed.get('name')}")
        else:
            send_reply(cid, "⚠️ رقم القسم غير صحيح.")
        return

    if msg in ("/status", "الحالة", "الحاله"):
        disc = state.get("__CUSTOM_DISCOUNT__", os.environ.get("MIN_DISCOUNT_PERCENT", "35"))
        targets_cnt = len(state.get("__CUSTOM_TARGETS__", []))
        send_reply(
            cid,
            f"📊 حالة الرادار:\n"
            f"• الحد الأدنى للخصم: {disc}%\n"
            f"• الأقسام المضافة يدوياً: {targets_cnt}\n"
            f"• وضع التشغيل: سيرفر مستقل 24/7 ✅"
        )
        return

    if msg in ("/run", "افحص الان", "افحص الآن"):
        send_reply(cid, "🚀 جاري تشغيل جولة فورية للمجموعات (A / B / C)...")
        subprocess.Popen([sys.executable, "run_all_groups.py"])
        return


def main():
    if not TOKEN:
        print("❌ NOW_TELEGRAM_TOKEN غير موجود.")
        return

    print("🎧 بدأ تشغيل ليسنر تيليجرام 24/7...")
    state = load_shared()
    offset = state.get("__LAST_TG_UPDATE_ID__", 0)

    while True:
        try:
            r = requests.get(
                f"https://api.telegram.org/bot{TOKEN}/getUpdates",
                params={"offset": offset + 1, "timeout": 30},
                timeout=40,
            )
            if r.status_code == 200:
                updates = r.json().get("result", [])
                for up in updates:
                    uid = up.get("update_id", 0)
                    if uid > offset:
                        offset = uid
                        st = load_shared()
                        st["__LAST_TG_UPDATE_ID__"] = offset
                        save_shared(st)

                    msg = up.get("message") or up.get("edited_message")
                    if not msg:
                        continue
                    cid = str(msg.get("chat", {}).get("id", ""))
                    if ALLOWED_CIDS and cid not in ALLOWED_CIDS:
                        continue
                    txt = msg.get("text", "")
                    if txt:
                        handle_command(cid, txt)
        except Exception as e:
            print(f"⚠️ خطأ في الليسنر: {e}")
            time.sleep(5)


if __name__ == "__main__":
    main()
