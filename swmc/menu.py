"""منوی دستورها (کنار کادر پیام) برای کاربر، مدیر پوشه و مدیر اصلی."""
import logging

import telebot

from . import logsafe, perms

log = logging.getLogger(__name__)

USER = [("start", "🏠 کتابخانه"), ("search", "🔎 جست‌وجو"), ("myid", "👤 آیدی و اشتراک من"),
        ("new", "🆕 منابع جدید"), ("popular", "🔥 منابع محبوب"), ("favorites", "⭐ نشان‌شده‌ها"),
        ("request", "📨 درخواست منبع"), ("plans", "💳 اشتراک و پرداخت"), ("help", "❓ راهنما")]
FOLDER_ADMIN = USER + [("folders", "📁 شمارهٔ پوشه‌ها"), ("addfolder", "➕ ساخت زیرپوشه"),
                       ("rename", "✏️ تغییر نام پوشه")]
ADMIN = FOLDER_ADMIN + [
    ("addfolders", "🗂 ساخت همهٔ پوشه‌ها"),
    ("pending", "📥 در انتظار انتشار"), ("jobs", "⏳ صف آرشیو"), ("status", "📊 وضعیت"), ("retry", "🔁 تلاش دوباره"),
    ("move", "↪️ انتقال پوشه"), ("delfolder", "🗑 حذف پوشه"), ("restorefolder", "♻️ بازگردانی پوشه"),
    ("grant", "⭐ اشتراک ویژه"), ("addadmin", "👥 افزودن مدیر پوشه"), ("deladmin", "🚫 حذف مدیر پوشه"),
    ("admins", "📋 مدیران پوشه"), ("addsource", "📡 افزودن منبع"), ("sources", "📡 فهرست منابع"),
    ("delsource", "✂️ حذف منبع"), ("tag", "🏷 قانون هشتگ"), ("untag", "🏷 حذف قانون هشتگ"), ("tags", "🏷 فهرست قانون‌ها"),
    ("syn", "📖 افزودن مترادف"), ("unsyn", "📖 حذف مترادف"), ("syns", "📖 مترادف‌ها"),
    ("apiclient", "🔑 کلاینت API تازه"), ("apiclients", "🔑 کلاینت‌های API"), ("apirevoke", "🔒 لغو کلید API"),
    ("voicebot", "🎙 تشخیص درس ویس"), ("aivoice", "🎙 تبدیل ویس با API"),
    ("review", "✅ صف تأیید و انتشار"), ("sourceuni", "🎓 دانشگاه منبع"),
    ("forceupdate", "🔄 درخواست /start از همه"), ("health", "🩺 سلامت"), ("selftest", "🧪 آزمایش سامانه"),
    ("aimodels", "🤖 مدل‌های هوش مصنوعی"), ("aitest", "🤖 آزمایش مدل"), ("aimodel", "🤖 انتخاب مدل"), ("airead", "🤖 خواندن متن فایل"),
    ("panel", "🗂 پنل مدیریت"), ("meta", "🏷 ثبت مشخصات"), ("rights", "📜 سند مجوز"), ("version", "🧬 ثبت نسخه"),
    ("takedown", "⛔ حذف به درخواست صاحب حق"), ("close", "✔️ بستن گزارش"), ("verify", "🔍 بررسی سلامت فایل‌ها"),
    ("setplan", "💳 تعریف طرح"), ("paid", "✅ تأیید پرداخت"), ("payfail", "❌ رد پرداخت"), ("refund", "↩️ بازپرداخت"),
    ("interval", "⏱ فاصلهٔ بکاپ"), ("pausesource", "⏸ توقف منبع"), ("resumesource", "▶️ ادامهٔ منبع"),
    ("skips", "📋 پیام‌های ردشده"),
    ("login", "🔐 ساخت SESSION_STRING")]

USAGE = {"retry": "/retry شمارهٔ‌job", "grant": "/grant آیدی روز   (۰ = لغو)", "rename": "/rename شماره عنوان",
         "move": "/move شماره مقصد   (۰ = ریشه)", "delfolder": "/delfolder شماره",
         "restorefolder": "/restorefolder شماره"}


# دکمه‌های همیشگی کنار کیبورد (غیرشیشه‌ای): هر فهرست یک ردیف
LIBRARY, SEARCH, NEW, POPULAR, FAVORITES = "📚 کتابخانه", "🔎 جست‌وجو", "🆕 تازه‌ها", "🔥 محبوب‌ها", "⭐ نشان‌شده‌ها"
PLANS, REQUEST, HELP = "💎 اشتراک", "📨 درخواست منبع", "❓ راهنما"
MORE = "☰ بیشتر"
ASSISTANT = "🤖 دستیار هوشمند"  # فقط برای مالک
REVIEW, PANEL, STATUS, SOURCES = "✅ صف تأیید", "🗂 پنل مدیریت", "📊 وضعیت", "📡 منابع"
ADMIN_KEYS = (REVIEW, PANEL, STATUS, SOURCES)
_USER_KEYS = [[LIBRARY, SEARCH], [NEW, FAVORITES, MORE]]
# دکمه‌های صفحه‌کلیدِ قبلی هم همچنان کار می‌کنند
KEYS = {key for row in _USER_KEYS for key in row} | {POPULAR, PLANS, REQUEST, HELP} | set(ADMIN_KEYS)


def reply_rows(admin=False) -> list:
    return ([[REVIEW, PANEL]] if admin else []) + _USER_KEYS  # وضعیت و منابع در پنل‌اند


def reply_keyboard(admin=False, owner=False):
    markup = telebot.types.ReplyKeyboardMarkup(resize_keyboard=True, is_persistent=True,
                                               input_field_placeholder="نام درس یا فایل را بنویسید…")
    for row in reply_rows(admin) + ([[ASSISTANT]] if owner else []):
        markup.row(*[telebot.types.KeyboardButton(text) for text in row])
    return markup


def commands_for(conn, cfg, user_id) -> list:
    if user_id in cfg.admin_ids:
        return ADMIN
    return FOLDER_ADMIN if perms.is_folder_admin(conn, user_id) else USER


def help_text(commands) -> str:
    return "\n".join(f"/{name} — {title}" for name, title in commands) + "\n\nبرای جست‌وجو، عبارت را مستقیم بفرستید."


def _build(commands):
    return [telebot.types.BotCommand(name, title) for name, title in commands]


def publish(bot, commands, user_id=None):
    """user_id=None: منوی همهٔ کاربران. خطای تلگرام ربات را متوقف نمی‌کند."""
    try:
        if user_id is None:
            bot.set_my_commands(_build(commands), scope=telebot.types.BotCommandScopeAllPrivateChats())
        elif commands == USER:  # منوی اختصاصی برداشته می‌شود
            bot.delete_my_commands(scope=telebot.types.BotCommandScopeChat(user_id))
        else:
            bot.set_my_commands(_build(commands), scope=telebot.types.BotCommandScopeChat(user_id))
    except Exception as error:  # مثلاً ادمینی که هنوز ربات را start نکرده
        log.warning("menu: %s", logsafe.redact(error))
