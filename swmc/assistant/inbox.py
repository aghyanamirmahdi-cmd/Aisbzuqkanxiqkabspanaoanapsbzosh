"""صندوق پیام مالک: منتظران جواب، «کی چی گفت»، خلاصهٔ بازه و خبر دادن.

همه فقط خواندنی‌اند و نتیجه فقط به خصوصی مالک می‌رود. گزارش و هشدار بدون AI است؛
«چی گفت» و خلاصه متن همان چت را (بدون شماره‌های بلند) به سرویس AI می‌فرستند.
"""
import logging
import re
import threading
import time
from collections import deque
from datetime import timedelta
from types import SimpleNamespace

from .. import classify, subsystem_manager
from . import askchats, dates, replies

log = logging.getLogger("swmc.assistant")
URGENT = re.compile(r"(?<!\w)(?:فوری|ضروری|سریع|همین الان|امشب|امروز|فردا|ددلاین|مهلت|امتحان|منتظر)")
LOOKBACK = 90  # روز، برای «چی گفت»
PER_CHAT, MAX_ALERTS, WINDOW = 60, 20, 600
DIGEST = ("این پیام‌ها را فارسی و کوتاه خلاصه کن: موضوع‌های اصلی، تصمیم‌ها، تاریخ‌ها و مهلت‌ها، "
          "و چیزی که مالک باید جواب بدهد.")


def norm(text) -> str:
    return " ".join((text or "").replace("ي", "ی").replace("ك", "ک").replace("\u200c", " ").split()).casefold()


def _line(row) -> str:
    when, _, name, text = row
    return f"{when.astimezone(replies.TEHRAN):%m-%d %H:%M} {name}: {text}"


def _age(delta) -> str:
    hours = int(delta.total_seconds() // 3600)
    return f"{hours // 24} روز" if hours >= 24 else f"{hours} ساعت" if hours else "کمتر از یک ساعت"


def report(waiting, now) -> str:
    if not waiting:
        return "📥 کسی منتظر جواب شما نیست (۷ روز اخیر)."
    rows = sorted(waiting, key=lambda w: (not URGENT.search(norm(w["text"])), w["when"]))
    lines = ["📥 منتظر جواب شما (🔴 یعنی واژه‌ای مثل فوری، امروز یا امتحان دارد):"]
    for w in rows:
        mark = "🔴" if URGENT.search(norm(w["text"])) else "❓" if re.search("[؟?]", w["text"]) else "•"
        what = f"{w['mentions']} تگ یا ریپلای نخوانده" if w.get("mentions") else w["text"][:120]
        lines.append(f"{mark} {w['name']} ({_age(now - w['when'])} پیش): {what}")
    return "\n".join(lines)


def register(cfg, conn, lock, account, say, now, post=classify._post):
    def meta(key):
        row = conn.execute("SELECT value FROM assistant_meta WHERE key=?", (key,)).fetchone()
        return row[0] if row else ""

    def put(key, value):
        with conn:
            conn.execute("INSERT OR REPLACE INTO assistant_meta VALUES(?,?)", (key, value))

    def think(question, lines):
        """None یعنی بدون AI؛ فراخواننده خود پیام‌ها را نشان می‌دهد."""
        if not getattr(cfg, "ai_key", ""):
            return None
        with lock:
            model = replies.chat_model(conn, getattr(cfg, "ai_model", ""))
        try:
            return askchats.answer(cfg, model, question, lines, post)
        except Exception as error:
            log.warning("inbox: %s", type(error).__name__)
            return None

    def waiting():
        say(report(account.waiting(now()), now())[:4000])

    def said(d):
        chat, topic, who = d["to_chat"], d["text"], d.get("who", "")
        rows, cut = account.history(chat["id"], now() - timedelta(days=LOOKBACK), now())
        member = None
        if who and chat["kind"] != "شخص":
            with lock:
                found = conn.execute("SELECT chat_id FROM assistant_nicknames WHERE nick=?", (norm(who),)).fetchone()
            member = (lambda r: r[1] == found[0]) if found else (lambda r: norm(who) in norm(r[2]))
        words = [w for w in norm(topic).split() if len(w) > 2] or [norm(topic)]
        hits = [i for i, r in enumerate(rows) if (not member or member(r)) and any(w in norm(r[3]) for w in words)]
        if hits:
            keep = sorted({j for i in hits[-12:] for j in range(max(0, i - 3), min(len(rows), i + 4))})
            chosen, note = [rows[j] for j in keep], ""
        else:
            chosen = [r for r in rows if not member or member(r)][-PER_CHAT:]
            note = f"واژهٔ «{topic}» در پیام‌ها نبود؛ از پیام‌های اخیر بررسی شد.\n"
        if not chosen:
            return say(f"پیامی از {who or chat['name']} در «{chat['name']}» در {LOOKBACK} روز اخیر پیدا نشد.")
        reply = think(f"{who or chat['name']} دربارهٔ {topic} چی گفت؟ تاریخ را هم بگو.", [_line(r) for r in chosen])
        if cut:
            note += "پیام‌ها زیاد بود؛ فقط بخش تازه‌تر بررسی شد.\n"
        say((f"{chat['name']}:\n{note}" + (reply or "\n".join(_line(r) for r in chosen[-10:])))[:4000])

    def digest(d):
        chat = d["to_chat"]
        start, end = dates.span(d.get("range", ""), now())
        rows, cut = account.history(chat["id"], start, end)
        head = f"🗞 {chat['name']} | {start:%m-%d %H:%M} تا {end:%m-%d %H:%M}"
        if not rows:
            return say(f"{head}\nپیام متنی‌ای نبود.")
        if cut:
            head += (f"\n⚠️ همهٔ بازه جا نشد؛ فقط از "
                     f"{rows[0][0].astimezone(replies.TEHRAN):%m-%d %H:%M} به بعد.")
        reply = think(DIGEST, [_line(r) for r in rows])
        say(f"{head}\n{len(rows)} پیام\n\n{reply or chr(10).join(_line(r) for r in rows[-15:])}"[:4000])

    def watches():
        with lock:
            rows = conn.execute("SELECT id,kind,value,name FROM assistant_watches ORDER BY id").fetchall()
        if not rows:
            return say("هشداری ندارید. مثلاً: «اگه کسی نوشت امتحان خبرم کن»")
        say("\n".join(f"• {'کلمهٔ' if k == 'word' else 'پیام'} «{name}»" for _, k, _, name in rows),
            [[(f"🔕 حذف {name}", f"aa:wx:{i}")] for i, _, _, name in rows[:20]])

    def watch(kind, value, name):
        with lock, conn:
            conn.execute("INSERT OR IGNORE INTO assistant_watches(kind,value,name) VALUES(?,?,?)", (kind, value, name))
        say(f"🔔 خبرتان می‌کنم ({'وقتی کسی بنویسد' if kind == 'word' else 'وقتی پیام بدهد'} «{name}»). "
            f"خاموش کردن: «هشدار {name} رو خاموش کن»")

    def unwatch(text):
        wanted = norm(text)
        with lock, conn:
            rows = conn.execute("SELECT id,name FROM assistant_watches").fetchall()
            found = [r for r in rows if norm(r[1]) == wanted] or [r for r in rows if wanted in norm(r[1])]
            if len(found) == 1:
                conn.execute("DELETE FROM assistant_watches WHERE id=?", (found[0][0],))
        if len(found) == 1:
            return say(f"🔕 هشدار «{found[0][1]}» خاموش شد.")
        watches()  # هیچ یا چندتا: مالک از فهرست انتخاب می‌کند

    def run(d):
        action = d["action"]
        try:
            if action == "inbox":
                waiting()
            elif action == "said":
                said(d)
            elif action == "digest":
                digest(d)
            elif action == "watch_word":
                word = norm(d["text"])
                if len(word) < 2:
                    return say("کلمه خیلی کوتاه است.")
                watch("word", word, d["text"])
            elif action == "watch_person":
                watch("person", str(d["to_chat"]["id"]), d["to_chat"]["name"])
            elif action == "unwatch":
                unwatch(d["text"])
            elif action == "watches":
                watches()
            elif action == "report_on":
                at = d["clock"].translate(dates.NUMBERS)
                if not re.fullmatch(r"([01]?\d|2[0-3]):[0-5]\d", at):
                    return say("ساعت را مثل 08:00 بنویسید.")
                at = at.zfill(5)
                with lock:
                    put("report_at", at)
                    put("report_day", f"{now():%Y-%m-%d}" if f"{now():%H:%M}" >= at else "")
                say(f"📥 هر روز ساعت {at} گزارش می‌فرستم. خاموش کردن: «گزارش روزانه رو خاموش کن»")
            elif action == "report_off":
                with lock:
                    put("report_at", "")
                say("گزارش روزانه خاموش شد.")
        except Exception as error:  # متن پیام‌ها در لاگ نمی‌آید
            if str(error) == "flood_wait":
                return say("❌ تلگرام گفته صبر کنیم (FloodWait).")
            log.warning("inbox: %s", type(error).__name__)
            say("❌ خواندن ممکن نشد.")

    def daily():
        """هر روز یک بار، پس از ساعت تعیین‌شده؛ ناموفق باشد دفعهٔ بعد."""
        moment = now()
        with lock:
            at, done = meta("report_at"), meta("report_day")
            if not at or account is None or done == f"{moment:%Y-%m-%d}" or f"{moment:%H:%M}" < at \
                    or not subsystem_manager.enabled(conn, "assistant"):
                return
        try:
            waiting()
        except Exception as error:
            return log.warning("daily report: %s", type(error).__name__)
        with lock:
            put("report_day", f"{moment:%Y-%m-%d}")

    def remove(number):
        with lock, conn:
            conn.execute("DELETE FROM assistant_watches WHERE id=?", (number,))

    return SimpleNamespace(run=run, daily=daily, remove=remove)


def watcher(bot, cfg, conn, lock):
    """برای account.listen: match ارزان است؛ alert فقط وقتی تطبیق دارد."""
    last, sent, guard = {}, deque(), threading.Lock()

    def match(chat_id, sender_id, text) -> list:
        plain = norm(text)
        with lock:
            if not subsystem_manager.enabled(conn, "assistant"):
                return []
            rows = conn.execute("SELECT id,kind,value,name FROM assistant_watches").fetchall()
        return [(number, name) for number, kind, value, name in rows
                if (kind == "person" and value == str(sender_id))
                or (kind == "word" and re.search(rf"(?<!\w){re.escape(value)}", plain))]

    def alert(hits, chat_id, title, sender, text):
        stamp = time.time()
        with guard:
            while sent and stamp - sent[0] > WINDOW:
                sent.popleft()
            fresh = [(n, name) for n, name in hits if stamp - last.get((n, chat_id), 0) >= 60]
            if not fresh or len(sent) >= MAX_ALERTS:
                return
            sent.append(stamp)
            for number, _ in fresh:
                last[(number, chat_id)] = stamp
        owner = getattr(cfg, "owner_id", 0) or next(iter(cfg.admin_ids))
        names = "، ".join(name for _, name in fresh)
        where = title if title and title != sender else "پیام خصوصی"
        bot.send_message(owner, f"🔔 {names}\n{sender} ({where}):\n{' '.join((text or '[رسانه]').split())[:500]}")

    return SimpleNamespace(match=match, alert=alert)
