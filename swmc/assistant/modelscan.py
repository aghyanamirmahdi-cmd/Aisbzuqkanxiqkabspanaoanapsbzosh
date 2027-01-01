"""سنجش مدل‌های سرویس AI برای گفت‌وگو و انتخاب با دکمه؛ فقط مالک.

مرحلهٔ ۱: هر مدل یک سؤال. مرحلهٔ ۲: ده مدل برتر دو سؤال دیگر. امتیاز ماشینی و تقریبی است،
برای همین نمونهٔ جواب هر پیشنهاد هم نشان داده می‌شود.
"""
import json
import logging
import re
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor

from .. import classify, subsystem_manager
from . import replies

log = logging.getLogger("swmc.assistant")
NOT_CHAT = re.compile("embed|whisper|tts|audio|speech|transcri|image|dall|video|sora|veo|flux|kling|midjourney|"
                      "moderation|rerank|realtime|ocr|deep-research", re.I)
LIMIT, FINALISTS, SHOW, WORKERS = 200, 10, 5, 4
FORMAL = re.compile("می[\\s\u200c]?باشد|می[\\s\u200c]?توانم|هستید|بفرمایید|نمایید")
PROBES = (
    # (پیام، history، نشانهٔ درست بودن)
    ("امتحان ساعت ۱۰:۱۵ شروع میشه و ۹۰ دقیقه‌ست، کی تموم میشه؟", [],
     re.compile("11:45|۱۱:۴۵|یازده و چهل|ربع (?:به|مونده به) (?:۱۲|12|دوازده)")),
    ("۱", [{"role": "assistant", "text": "۱ جزوهٔ فیزیولوژی رو پیدا کنم یا ۲ آناتومی؟"}],
     re.compile("فیزیو")),
    ("خیلی رو مخی", [{"role": "assistant", "text": "فربد جان چطور می‌تونم کمک کنم؟"}],
     re.compile("ببخش|حق|باشه|اوکی|شرمنده|کوتاه")),
)


def _post(request):
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.load(response)


def candidates(names) -> list:
    return [n for n in names if not NOT_CHAT.search(n) and replies.MODEL_NAME.fullmatch(n)
            and len(f"mb:set:{n}".encode()) <= 64][:LIMIT]


def probe(cfg, model, number, post):
    """(امتیاز، ثانیه، جواب) یا None اگر مدل جواب قابل‌استفاده نداد."""
    message, history, right = PROBES[number]
    payload = {"message": message, "history": history, "library_titles": [], "style_samples": [],
               "owner_knowledge": []}
    for attempt in (1, 2):
        start = time.monotonic()
        try:
            answer = classify._ask(cfg.ai_key, model, cfg.ai_url, replies.SYSTEM, payload, post)
            break
        except urllib.error.HTTPError as error:
            if error.code != 429 or attempt == 2:
                return None
            time.sleep(5)
        except Exception:
            return None
    text = answer.get("reply") if answer else None
    if not isinstance(text, str) or not text.strip():
        return None
    text = " ".join(text.split())
    casual = not (replies.STIFF.search(text) or FORMAL.search(text))
    score = 2 + 3 * bool(right.search(text)) + 2 * casual + (len(text) <= 200)
    return score, time.monotonic() - start, text


def scan(cfg, names, post=_post) -> tuple:
    """(پیشنهادها [(مدل، امتیاز، ثانیه، نمونه)] از بهترین، تعداد بی‌جواب)."""
    with ThreadPoolExecutor(WORKERS) as pool:
        first = list(pool.map(lambda n: (n, probe(cfg, n, 0, post)), names))
        alive = [(n, r) for n, r in first if r]
        best = sorted(alive, key=lambda x: (-x[1][0], x[1][1]))[:FINALISTS]

        def finish(item):
            name, one = item
            results = [one] + [probe(cfg, name, i, post) for i in (1, 2)]
            total = sum(r[0] for r in results if r)
            seconds = sum(r[1] for r in results if r) / sum(map(bool, results))
            return name, total, seconds, (results[-1] or one)[2]

        ranked = sorted(pool.map(finish, best), key=lambda x: (-x[1], x[2]))
    return ranked[:SHOW], len(names) - len(alive)


def register(bot, types, cfg, conn, lock, spawn=None, post=_post, listing=classify.models):
    spawn = spawn or (lambda job: threading.Thread(target=job, daemon=True).start())
    running = threading.Lock()

    def mine(chat, user_id):
        return chat.type == "private" and subsystem_manager.is_owner(cfg, user_id)

    def markup(buttons):
        keyboard = types.InlineKeyboardMarkup(row_width=1)
        for title, data in buttons:
            keyboard.add(types.InlineKeyboardButton(title[:60], callback_data=data))
        return keyboard

    def menu_view():
        with lock:
            current = replies.chat_model(conn, getattr(cfg, "ai_model", ""))
        return (f"🧠 مدل گفت‌وگو: {current}",
                markup([("🔍 سنجش همهٔ مدل‌ها و پیشنهاد", "mb:ask"), ("↩️ برگشت به پیش‌فرض", "mb:set:default"),
                        ("خانه", "ap:home")]))

    def run(chat_id, names):
        try:
            ranked, dead = scan(cfg, names, post)
            if not ranked:
                return bot.send_message(chat_id, "هیچ مدلی جواب نداد. کلید، اعتبار و آدرس سرویس را ببینید.")
            lines = ["بهترین‌ها (امتیاز تقریبی است؛ نمونهٔ جواب به «خیلی رو مخی» را هم ببینید):"]
            for place, (name, score, seconds, sample) in enumerate(ranked, 1):
                lines.append(f"\n{place}. {name}\nامتیاز {score} از 24 — {seconds:.1f} ثانیه\n«{sample[:150]}»")
            if dead:
                lines.append(f"\n{dead} مدل جواب قابل‌استفاده نداد.")
            bot.send_message(chat_id, "\n".join(lines)[:4000], reply_markup=markup(
                [(f"✅ {n}. {r[0]}", f"mb:set:{r[0]}") for n, r in enumerate(ranked, 1)]))
        except Exception as error:
            log.warning("scan: %s", type(error).__name__)
            bot.send_message(chat_id, "سنجش کامل نشد. دوباره امتحان کنید.")
        finally:
            running.release()

    @bot.message_handler(commands=["model_scan"], chat_types=["private"],
                         func=lambda m: mine(m.chat, m.from_user.id))
    def command(m):
        text, keyboard = menu_view()
        bot.send_message(m.chat.id, text, reply_markup=keyboard)

    @bot.callback_query_handler(func=lambda c: (c.data or "").startswith("mb:"))
    def press(c):
        if c.message is None or not mine(c.message.chat, c.from_user.id):
            return bot.answer_callback_query(c.id, "فقط مالک.")
        _, action, *rest = c.data.split(":", 2)
        chat_id = c.message.chat.id
        if action == "set" and rest and replies.MODEL_NAME.fullmatch(rest[0]):
            with lock, conn:
                if rest[0] == "default":
                    conn.execute("DELETE FROM assistant_meta WHERE key='model'")
                else:
                    conn.execute("INSERT OR REPLACE INTO assistant_meta VALUES('model',?)", (rest[0],))
            bot.answer_callback_query(c.id, "انتخاب شد.")
            text, keyboard = menu_view()
            return bot.send_message(chat_id, "✅ " + text, reply_markup=keyboard)
        bot.answer_callback_query(c.id)
        if action == "home":
            text, keyboard = menu_view()
            return bot.send_message(chat_id, text, reply_markup=keyboard)
        if action not in ("ask", "go"):
            return None
        if not cfg.ai_key:
            return bot.send_message(chat_id, "GAPGPT_API_KEY تنظیم نشده.")
        try:
            names = candidates(listing(cfg.ai_key, cfg.ai_url))
        except Exception as error:
            return bot.send_message(chat_id, f"❌ {classify.failure(error)}")
        if not names:
            return bot.send_message(chat_id, "مدل گفت‌وگویی پیدا نشد.")
        if action == "ask":
            return bot.send_message(
                chat_id, f"{len(names)} مدل سنجیده می‌شود (حدود {len(names) + 2 * min(FINALISTS, len(names))} درخواست). "
                         "از اعتبار سرویس کم می‌شود و چند دقیقه طول می‌کشد.",
                reply_markup=markup([("▶️ شروع سنجش", "mb:go"), ("انصراف", "mb:home")]))
        if not running.acquire(blocking=False):
            return bot.send_message(chat_id, "سنجش در حال انجام است.")
        bot.send_message(chat_id, "⏳ شروع شد؛ نتیجه همین‌جا می‌آید.")
        spawn(lambda: run(chat_id, names))
