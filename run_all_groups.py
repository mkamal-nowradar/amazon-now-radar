import os
import json
import subprocess
import sys
import requests
from dotenv import load_dotenv

load_dotenv()

TOKEN = (os.environ.get("NOW_TELEGRAM_TOKEN") or os.environ.get("TELEGRAM_TOKEN") or "").strip()
CHAT_ID = (os.environ.get("NOW_CHAT_ID") or os.environ.get("CHAT_ID") or "").strip()


def run_parallel_groups():
    procs = []
    for g in ("a", "b", "c"):
        env = os.environ.copy()
        env["SCAN_GROUP"] = g
        p = subprocess.Popen([sys.executable, "amazon_now_bot.py"], env=env)
        procs.append((g, p))

    for g, p in procs:
        p.wait()
        print(f"✅ انتهت عملية المجموعة [{g.upper()}] بكود خروج: {p.returncode}")


def send_combined_summary():
    total_items = 0
    total_sent = 0
    max_disc = 0
    all_healthy = True
    areas = []
    found_any = False

    for g in ("a", "b", "c"):
        path = f"sent_now_{g}.json"
        if not os.path.exists(path):
            continue
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            st = data.get("__LAST_STATS__")
            if isinstance(st, dict):
                found_any = True
                areas.append(str(st.get("area", "NOT_CHECKED")))
                total_items += int(st.get("items", 0) or 0)
                total_sent += int(st.get("sent", 0) or 0)
                d = int(st.get("max_disc", 0) or 0)
                if d > max_disc:
                    max_disc = d
                if not bool(st.get("session_healthy", True)):
                    all_healthy = False
        except Exception:
            pass

    if TOKEN and CHAT_ID and found_any:
        status_text = "سليمة ✅" if all_healthy else "تحذير ⚠️"
        area_ok = bool(areas) and all(a == "ALEXANDRIA" for a in areas)
        area_line = "📍 المنطقة: الإسكندرية ✅\n" if area_ok else f"📍 المنطقة: ⚠️ مش إسكندرية ({', '.join(areas)})\n"
        text = (
            "🏁 انتهت جولة Amazon Now:\n"
            f"{area_line}"
            f"• المنتجات المفحوصة: {total_items}\n"
            f"• العروض المُرسلة: {total_sent}\n"
            f"• أعلى خصم: {max_disc}%\n"
            f"• حالة الجلسة: {status_text}"
        )
        for cid in [c.strip() for c in CHAT_ID.split(",") if c.strip()]:
            try:
                requests.post(
                    f"https://api.telegram.org/bot{TOKEN}/sendMessage",
                    json={"chat_id": cid, "text": text, "disable_web_page_preview": True},
                    timeout=15,
                )
            except Exception:
                pass


if __name__ == "__main__":
    run_parallel_groups()
    send_combined_summary()
