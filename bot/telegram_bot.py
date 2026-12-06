# -*- coding: utf-8 -*-
"""ربات تلگرام پلتفرم: به /start جواب می‌دهد، فایل می‌گیرد و آن را به «فایل‌های سایت» تبدیل می‌کند.

فقط کتابخانهٔ استاندارد (long polling)؛ روی Render / VPS / cPanel (با Python 3.8+) اجرا می‌شود.

اجرا:   python telegram_bot.py
متغیرها: TELEGRAM_BOT_TOKEN  SITE_URL  BOT_LINK_SECRET  [BOT_NAME]  [PORT]  [BOT_LINK_INTERVAL_SECONDS]

دستورها:
  /start          خوش‌آمد و راهنما           /link کد     اتصال به حساب سایت (کد را از سایت بگیرید)
  /files          ۱۵ فایل آخر                /get شماره   ارسال دوبارهٔ فایل با file_id (بدون دانلود)
  /status         وضعیت اتصال به سایت        هر فایلی که بفرستید → ذخیره در سایت
"""
import json
import logging
import os
import re
import sys
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlparse

import bot_link

log = logging.getLogger("telegram_bot")
MEDIA_KINDS = ("document", "video", "audio", "voice", "animation", "video_note", "photo")
BOT_FILE_LIMIT = 20 * 1024 * 1024


def human_size(n):
    n = float(n or 0)
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return ("%d %s" % (n, unit)) if unit == "B" else ("%.1f %s" % (n, unit))
        n /= 1024.0


def extract_media(msg):
    for kind in MEDIA_KINDS:
        v = msg.get(kind)
        if kind == "photo" and isinstance(v, list) and v:
            v = max([p for p in v if isinstance(p, dict)], key=lambda p: p.get("file_size") or 0, default=None)
        if isinstance(v, dict) and v.get("file_id"):
            return kind, v
    return None, None


class Bot(object):
    def __init__(self, token, site_url, secret, api_base="https://api.telegram.org"):
        self.token, self.site, self.secret = token, site_url.rstrip("/"), secret
        self.api_base = api_base.rstrip("/")
        self.pool = ThreadPoolExecutor(max_workers=4)
        self.stop = threading.Event()
        self.username = ""
        self.link = None  # BotLink (keep-alive)

    # ── Telegram API ──
    def tg(self, method, params=None, timeout=30):
        req = urllib.request.Request("%s/bot%s/%s" % (self.api_base, self.token, method),
                                     data=json.dumps(params or {}).encode(), method="POST",
                                     headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.loads(r.read().decode())
        except urllib.error.HTTPError as e:
            try:
                body = json.loads(e.read().decode())
            except Exception:
                body = {}
            return {"ok": False, "error_code": e.code, "description": body.get("description", "")}
        except Exception as e:  # قطعی شبکه/timeout؛ حلقه نباید بمیرد
            return {"ok": False, "error_code": 0, "description": type(e).__name__}

    def say(self, chat_id, text, reply_to=None):
        p = {"chat_id": chat_id, "text": text[:4000], "disable_web_page_preview": True}
        if reply_to:
            p["reply_to_message_id"] = reply_to
            p["allow_sending_without_reply"] = True
        return self.tg("sendMessage", p)

    # ── سایت ──
    def site_post(self, path, body, timeout=75):
        """POST امضاشده؛ (status, json). timeout بلند چون بیدار شدن سایت خوابیده ~۵۰ ثانیه است."""
        url = self.site + path
        for attempt in (1, 2):
            ts = str(int(time.time()))
            req = urllib.request.Request(url, data=json.dumps(body).encode(), method="POST", headers={
                "Content-Type": "application/json", "X-Bot-Link-Ts": ts,
                "X-Bot-Link-Sig": bot_link._sign(self.secret, ts, "POST", urlparse(url).path)})
            try:
                with urllib.request.urlopen(req, timeout=timeout) as r:
                    return r.status, json.loads(r.read().decode() or "{}")
            except urllib.error.HTTPError as e:
                try:
                    return e.code, json.loads(e.read().decode() or "{}")
                except Exception:
                    return e.code, {}
            except Exception:
                if attempt == 2:
                    return 0, {}
                time.sleep(5)
        return 0, {}

    @staticmethod
    def detail(data, default):
        d = data.get("detail") if isinstance(data, dict) else None
        return d if isinstance(d, str) and d else default

    # ── دستورها ──
    WELCOME = ("سلام 👋\nمن ربات پلتفرم هستم.\n\n"
               "۱) در سایت وارد شوید و از بخش «فایل‌ها ← اتصال تلگرام» یک کد بگیرید.\n"
               "۲) همین‌جا بفرستید:  /link کد\n"
               "۳) از آن به بعد هر فایلی (PDF، عکس، ویدیو، صدا و...) که اینجا بفرستید در «فایل‌های سایت» ذخیره می‌شود "
               "و قابل دانلود است. برای کیفیت اصلی، عکس را به‌صورت «File» بفرستید.\n\n"
               "/files فایل‌های اخیر · /get شماره ارسال دوبارهٔ فایل · /status وضعیت اتصال")

    def cmd_link(self, m, code):
        if not code:
            return self.say(m["chat"]["id"], "کد را بعد از دستور بنویسید، مثل:\n/link AB12CD34", m["message_id"])
        u = m.get("from") or {}
        st, data = self.site_post("/api/bot-link/link", {"code": code, "telegram_user_id": u.get("id", 0),
                                                          "username": u.get("username") or ""})
        if st == 200:
            self.say(m["chat"]["id"], "✅ حساب شما به سایت وصل شد.\nحالا هر فایلی بفرستید در «فایل‌های سایت» ذخیره می‌شود.", m["message_id"])
        elif st == 0:
            self.say(m["chat"]["id"], "⚠️ اتصال به سایت برقرار نشد (شاید در حال بیدار شدن است). چند لحظه بعد دوباره امتحان کنید.", m["message_id"])
        elif st in (401, 503):
            self.say(m["chat"]["id"], "⚠️ کلید BOT_LINK_SECRET ربات و سایت یکی نیست. به مدیر خبر بدهید.", m["message_id"])
        else:
            self.say(m["chat"]["id"], "❌ " + self.detail(data, "اتصال انجام نشد."), m["message_id"])

    def cmd_files(self, m):
        st, data = self.site_post("/api/bot-link/files", {"telegram_user_id": m["from"]["id"]})
        if st == 200:
            rows = data.get("files") or []
            if not rows:
                return self.say(m["chat"]["id"], "هنوز فایلی ندارید. یک فایل برای من بفرستید.", m["message_id"])
            lines = ["#%s  %s  (%s)%s" % (f["id"], f["name"], human_size(f["size"]), "  ✈️" if f.get("in_telegram") else "")
                     for f in rows]
            self.say(m["chat"]["id"], "فایل‌های اخیر:\n" + "\n".join(lines) + "\n\n✈️ = قابل ارسال دوباره با /get شماره",
                     m["message_id"])
        elif st == 404:
            self.say(m["chat"]["id"], "اول حساب را وصل کنید: /link کد", m["message_id"])
        else:
            self.say(m["chat"]["id"], "❌ " + self.detail(data, "دریافت فهرست ممکن نشد."), m["message_id"])

    def cmd_get(self, m, arg):
        if not arg.strip().lstrip("#").isdigit():
            return self.say(m["chat"]["id"], "شمارهٔ فایل را بنویسید، مثل:\n/get 12", m["message_id"])
        st, data = self.site_post("/api/bot-link/file-ref", {"telegram_user_id": m["from"]["id"], "id": int(arg.strip().lstrip("#"))})
        if st != 200:
            return self.say(m["chat"]["id"], "❌ " + self.detail(data, "فایل پیدا نشد."), m["message_id"])
        r = self.tg("sendDocument", {"chat_id": m["chat"]["id"], "document": data["file_id"], "caption": data.get("name", "")[:200]})
        if not r.get("ok"):
            self.say(m["chat"]["id"], "❌ ارسال فایل ناموفق بود: " + str(r.get("description", ""))[:150], m["message_id"])

    def cmd_status(self, m):
        t0 = time.time()
        try:
            with urllib.request.urlopen(self.site + "/health", timeout=75) as r:
                site = "🟢 سایت در دسترس (%d ms)" % int((time.time() - t0) * 1000) if r.status == 200 else "🔴 سایت پاسخ نامناسب داد"
        except Exception:
            site = "🔴 سایت در دسترس نیست"
        st, _ = self.site_post("/api/bot-link/files", {"telegram_user_id": m["from"]["id"]}, timeout=30)
        acct = {200: "🟢 حساب شما وصل است", 404: "⚪️ حساب وصل نیست (/link کد)"}.get(st, "🟠 وضعیت حساب نامشخص")
        ka = ""
        if self.link:
            s = self.link.status
            ka = "\n" + ("🟢 heartbeat به سایت برقرار" if s.get("site_ok") else "🔴 heartbeat به سایت ناموفق (%s)" % (s.get("site_error") or "هنوز اجرا نشده"))
        self.say(m["chat"]["id"], site + "\n" + acct + ka, m["message_id"])

    def handle_media(self, m, kind, media):
        size = int(media.get("file_size") or 0)
        if size > BOT_FILE_LIMIT:
            return self.say(m["chat"]["id"], "❌ حداکثر حجم فایل برای ربات ۲۰ مگابایت است (محدودیت تلگرام).", m["message_id"])
        self.tg("sendChatAction", {"chat_id": m["chat"]["id"], "action": "upload_document"})
        st, data = self.site_post("/api/bot-link/ingest", {
            "telegram_user_id": m["from"]["id"], "chat_id": m["chat"]["id"], "message_id": m["message_id"],
            "file_unique_id": media.get("file_unique_id") or media["file_id"][:64], "kind": kind,
            "file_name": media.get("file_name") or "", "mime_type": media.get("mime_type") or "", "file_size": size})
        cid, mid = m["chat"]["id"], m["message_id"]
        if st == 201:
            note = "\n(این فایل از قبل در سایت بود)" if data.get("duplicate") else ""
            hint = "\nبرای کیفیت اصلی، عکس را به‌صورت File بفرستید." if kind == "photo" else ""
            self.say(cid, "✅ در سایت ذخیره شد%s\n📄 %s\n📦 %s\n🆔 شمارهٔ فایل: %s\nسایت ← بخش «فایل‌ها»%s" % (
                note, data.get("name"), human_size(data.get("size")), data.get("id"), hint), mid)
        elif st == 404:
            self.say(cid, "اول باید حساب تلگرام را به سایت وصل کنید:\nدر سایت از «فایل‌ها ← اتصال تلگرام» کد بگیرید و اینجا بفرستید: /link کد", mid)
        elif st == 0:
            self.say(cid, "⚠️ اتصال به سایت برقرار نشد (شاید در حال بیدار شدن است). یک دقیقه بعد دوباره بفرستید.", mid)
        elif st in (401, 503):
            self.say(cid, "⚠️ کلید BOT_LINK_SECRET ربات و سایت یکی نیست. به مدیر خبر بدهید.", mid)
        else:
            self.say(cid, "❌ " + self.detail(data, "ذخیره نشد."), mid)

    def handle(self, upd):
        m = upd.get("message")
        if not isinstance(m, dict) or (m.get("chat") or {}).get("type") != "private" or not m.get("from"):
            return  # گروه ذخیره‌سازی و کانال‌ها نادیده گرفته می‌شوند
        text = (m.get("text") or "").strip()
        kind, media = extract_media(m)
        if media:
            return self.handle_media(m, kind, media)
        mt = re.match(r"^/(\w+)(?:@\w+)?\s*(.*)$", text, re.S)
        if not mt:
            return self.say(m["chat"]["id"], "فایل بفرستید تا در سایت ذخیره شود، یا /help را بزنید.", m["message_id"])
        cmd, arg = mt.group(1).lower(), mt.group(2).strip()
        if cmd == "start":
            return self.cmd_link(m, arg) if arg else self.say(m["chat"]["id"], self.WELCOME, m["message_id"])
        if cmd == "help":
            return self.say(m["chat"]["id"], self.WELCOME, m["message_id"])
        if cmd == "link":
            return self.cmd_link(m, arg)
        if cmd == "files":
            return self.cmd_files(m)
        if cmd == "get":
            return self.cmd_get(m, arg)
        if cmd == "status":
            return self.cmd_status(m)
        self.say(m["chat"]["id"], "دستور ناشناخته. /help", m["message_id"])

    def safe_handle(self, upd):
        try:
            self.handle(upd)
        except Exception:
            log.exception("update failed")

    # ── حلقهٔ اصلی ──
    def run(self):
        me = self.tg("getMe")
        if not me.get("ok"):
            raise SystemExit("توکن ربات نامعتبر است یا Telegram در دسترس نیست: %s" % me.get("description", ""))
        self.username = me["result"].get("username", "")
        log.info("bot @%s ready", self.username)
        self.tg("deleteWebhook", {"drop_pending_updates": False})  # webhook فعال جلوی getUpdates را می‌گیرد
        offset = 0
        while not self.stop.is_set():
            r = self.tg("getUpdates", {"offset": offset, "timeout": 50, "allowed_updates": ["message"]}, timeout=65)
            if not r.get("ok"):
                code = r.get("error_code")
                if code == 401:
                    raise SystemExit("توکن ربات نامعتبر است.")
                if code == 409:
                    log.error("Conflict: ربات هم‌زمان جای دیگری هم در حال اجراست (فقط یک نمونه با یک توکن)")
                    time.sleep(15)
                else:
                    time.sleep(5)
                continue
            for upd in r.get("result", []):
                offset = max(offset, upd["update_id"] + 1)
                self.pool.submit(self.safe_handle, upd)


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    token, site, secret = (os.environ.get(k, "") for k in ("TELEGRAM_BOT_TOKEN", "SITE_URL", "BOT_LINK_SECRET"))
    missing = [k for k, v in (("TELEGRAM_BOT_TOKEN", token), ("SITE_URL", site), ("BOT_LINK_SECRET", secret)) if not v]
    if missing:
        raise SystemExit("این متغیرها تنظیم نشده‌اند: " + ", ".join(missing))
    bot = Bot(token, site, secret, os.environ.get("TELEGRAM_API_BASE_URL", "https://api.telegram.org"))
    bot.link = bot_link.start_from_env()  # keep-alive دوطرفه + سرور /ping برای بیدار نگه داشتن خود ربات
    try:
        bot.run()
    except KeyboardInterrupt:
        sys.exit(0)


if __name__ == "__main__":
    main()
