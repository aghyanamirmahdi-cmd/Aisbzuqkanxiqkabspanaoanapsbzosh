"""جست‌وجو در تلگرام با اکانت اصلی؛ فقط مالک. نتیجه فقط به خصوصی مالک با ربات می‌رود
(ممکن است از چت‌های خصوصی باشد) و ذخیره یا به AI فرستاده نمی‌شود."""
import logging
import re

from .. import subsystem_manager
from . import handlers, persona

log = logging.getLogger("swmc.assistant")
VERB = re.compile(r"(?:سرچش?|جست[\s\u200c]?و?[\s\u200c]?جوش?)[\s\u200c]*(?:کن(?:ید)?|بزن(?:ید)?)(?!\w)"
                  r"|(?<!\w)بگرد(?:ید)?(?!\w)|پیدا[\s\u200c]*کن(?:ید)?(?!\w)")
PLACE = re.compile(r"(?:(?<!\w)(?:توی|تو|در|داخل)\s+)?تلگرام(?:م)?")
FILLER = re.compile(r"(?<!\w)(?:برام|برایم|واسم|برا من|برای من|لطفا|لطفاً|دنبال|بی‌زحمت|رو|را|یه|یک)(?!\w)")


def query(text, name="") -> str:
    """«توی تلگرام X رو سرچ کن» ← X؛ اگر درخواست جست‌وجو در تلگرام نیست «»."""
    text = persona.clean(text or "")
    if not (PLACE.search(text) and VERB.search(text)):
        return ""
    if name:
        text = re.sub(rf"(?<!\w){re.escape(persona.clean(name))}(?:\s+جان|\s+جون)?(?!\w)", " ", text)
    text = FILLER.sub(" ", VERB.sub(" ", PLACE.sub(" ", text)))
    return " ".join(text.split()).strip(" ،,.!؟?:")[:100]


def report(words, messages, public) -> str:
    lines = [f"🔎 «{words}» در تلگرام"]
    if public:
        lines.append("\nکانال‌ها و گروه‌های عمومی:")
        lines += [f"• {title} — https://t.me/{username}" for title, username in public]
    if messages:
        lines.append("\nپیام‌ها در چت‌های شما:")
        lines += [f"• {title} ({date}): {text}" + (f"\n{link}" if link else "") for title, date, text, link in messages]
    if not (public or messages):
        lines.append("چیزی پیدا نشد. عبارت کوتاه‌تر امتحان کنید.")
    return "\n".join(lines)[:4000]


def register(bot, cfg, conn, lock, account=None):
    def owner():
        return getattr(cfg, "owner_id", 0) or next(iter(cfg.admin_ids))

    def run(words):
        if account is None:
            return bot.send_message(owner(), "برای جست‌وجو اکانت اصلی لازم است: /login_assistant")
        try:
            messages, public = account.search(words)
        except Exception as error:
            log.warning("search: %s", type(error).__name__)
            return bot.send_message(owner(), "جست‌وجوی تلگرام انجام نشد.")
        bot.send_message(owner(), report(words, messages, public))

    def find(m) -> bool:
        """درخواست مالک به دستیار؛ True یعنی جست‌وجو بود."""
        with lock:
            words = query(m.text, persona.name(conn))
        if not words:
            return False
        run(words)
        return True

    @bot.message_handler(commands=["tg_search"], chat_types=["private"],
                         func=lambda m: m.chat.type == "private" and handlers.genuine_owner(cfg, m))
    def command(m):
        words = m.text.partition(" ")[2].strip()
        with lock:
            on = subsystem_manager.enabled(conn, "assistant")
        if not on:
            return bot.send_message(m.chat.id, "دستیار خاموش است: /assistant_on")
        if not words:
            return bot.send_message(m.chat.id, "قالب: /tg_search عبارت")
        run(words[:100])

    # بدون صدا زدن اسم، در خصوصی ربات
    @bot.message_handler(content_types=["text"], chat_types=["private"],
                         func=lambda m: m.chat.type == "private" and not m.text.startswith("/")
                         and handlers.genuine_owner(cfg, m) and bool(query(m.text)))
    def plain(m):
        with lock:
            if not subsystem_manager.enabled(conn, "assistant"):
                return bot.send_message(m.chat.id, "دستیار خاموش است: /assistant_on")
        find(m)

    return find
