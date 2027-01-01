"""پنل دکمه‌ای مالک: /assistant در چت خصوصی."""
import time

from .. import menu, subsystem_manager
from . import identity, persona, replies

PAGE = 6
HELP = {
    "start": ("شروع و گفت‌وگو", """روشن و خاموش (چت خصوصی ربات)
/assistant_on و /assistant_off — دستیار
/library_on و /library_off — کتابخانه
/modules — وضعیت هر دو
/assistant — همین پنل

صحبت کردن
اسمت از این به بعد نیلا — نام‌گذاری
نیلا، سلام — صدا زدن دستیار
/forget — پاک کردن حافظهٔ همین گفت‌وگو
/dm on یا /dm off — پیش‌نویس برای پی‌وی دیگران

پرسیدن از چت‌های خودتان (فقط خصوصی ربات)
/do — کارهای اکانت با دکمه (ارسال، فوروارد، یادآوری و…)
یا بنویسید: به علی بگو دیر می‌رسم
ویس خودتان به ربات هم دستور است (/assistant_voice نام‌مدل)
شنبهٔ بعد به علی بگو… | لقب علی رو بذار داداش
همونو برای رضا هم بفرست | چند کار در یک جمله

صندوق پیام
کی منتظر جوابمه؟ | هر روز ساعت 8 گزارش بده
علی درباره امتحان چی گفت؟ | خلاصه گروه کلاس از دیروز
اگه کسی نوشت امتحان خبرم کن | وقتی علی پیام داد خبرم کن
پیگیری و کارها
اگه علی تا شب جواب نداد یادم بنداز | پیگیری‌ها
هر شنبه ساعت 10 یادم بنداز گزارش
قول‌هام رو از چت‌ها دربیار | کارهام | کار جدید: …
/chats — فهرست چت‌ها
/ask اسم چت | سؤال"""),
    "group": ("گروه‌ها", """این‌ها را داخل گروه بزنید:
/assistant_chat on یا off — فعال بودن گروه
/whoami_mode user — پاسخ با اکانت اصلی
/whoami_mode bot — پاسخ با ربات
/whoami_mode manual — بدون پاسخ به اعضا
/assistant_auto on یا off — پاسخ خودکار اعضا
/assistant_learn on|off|status|wipe — یادگیری لحن گروه
/myprofile، /forgetme، /rememberme — برای همهٔ اعضا

بدون عضویت ربات (خصوصی ربات):
/account_groups — فهرست گروه‌ها
/account_learn on|off|status|wipe اسم‌گروه
/account_auto on|off اسم‌گروه

/assistant_model نام‌مدل — مدل هوشمندتر فقط برای گفت‌وگو
/model_scan — سنجش مدل‌ها و انتخاب با دکمه
/tg_search عبارت — جست‌وجو در تلگرام (نتیجه در خصوصی)
/assistant_status — وضعیت گروه
/assistant_test — پیام آزمایشی

برای شنیدن اسم در گروه، در BotFather دستور /setprivacy را Disable کنید."""),
    "know": ("دانش و سبک", """چت خصوصی ربات:
/know_add عنوان | متن — افزودن دانش
/know — فهرست دانش
/know_del شماره یا نام‌فایل — حذف
فایل PDF یا docx با کپشن «دانش» — افزودن فایل
/style_add متن — نمونهٔ سبک نوشتن شما
/style — دیدن و حذف نمونه‌ها"""),
    "teach": ("آموزش", """مالک:
/lesson_add عنوان | متن درس | پرسش
/colleague_add آیدی — افزودن همکار
/colleague_remove آیدی — حذف همکار
/training — درس‌ها و پیشرفت

همکار:
/myid — دیدن آیدی
/learn — درس‌ها
/answer شماره‌درس پاسخ"""),
    "tools": ("اتصال و آزمایش", """چت خصوصی ربات:
/login_assistant — ساخت Session دستیار
/fulltest — آزمایش جامع
/health — سلامت و نسخهٔ کد"""),
}


def help_page(topic=None):
    back = [[("راهنما", "ap:help"), ("خانه", "ap:home")]]
    if topic is None:
        return ("راهنمای دستورها؛ یک بخش را انتخاب کنید.",
                [[(title, f"ap:help:{key}")] for key, (title, _) in HELP.items()] + [[("خانه", "ap:home")]])
    if topic not in HELP:
        raise ValueError(topic)
    return "\n\n".join(HELP[topic]), back
LABELS = {"user_account": "اکانت اصلی", "bot_account": "ربات", "manual": "دستی"}


def home(conn, has_account):
    on = subsystem_manager.enabled(conn, "assistant")
    waiting = len(pending(conn))
    text = (f"دستیار هوشمند\nوضعیت: {'روشن' if on else 'خاموش'}\n"
            f"اسم: {persona.name(conn) or 'تنظیم نشده (بنویسید: اسمت از این به بعد نیلا)'}\n"
            f"اکانت اصلی: {'تنظیم شده' if has_account else 'تنظیم نشده'}\nپاسخ: فقط با تأیید شما")
    return text, [[("خاموش کردن" if on else "روشن کردن", "ap:ask" if on else "ap:mod:1")],
                  [("گروه‌ها", "ap:chats:0"), (f"صف تأیید ({waiting})", "ap:queue")],
                  [("✉️ کارهای اکانت", "aa:menu")],
                  [("🧠 انتخاب مدل هوشمند", "mb:home")],
                  [("📖 راهنمای دستورها", "ap:help")]]


def pending(conn):
    return conn.execute("SELECT id,chat_id,draft FROM assistant_pending WHERE status='pending' AND created>? "
                        "ORDER BY id", (time.time() - replies.EXPIRE,)).fetchall()


def chats(conn, page):
    rows = [r[0] for r in conn.execute("SELECT chat_id FROM assistant_chats ORDER BY chat_id")]
    buttons = [[(f"{c} | {'روشن' if identity.settings(conn, c)['enabled'] else 'خاموش'}", f"ap:chat:{c}")]
               for c in rows[page * PAGE:(page + 1) * PAGE]]
    move = [(t, f"ap:chats:{p}") for t, p, ok in (("قبلی", page - 1, page > 0),
                                                 ("بعدی", page + 1, len(rows) > (page + 1) * PAGE)) if ok]
    text = "گروه‌ها" if rows else "هنوز گروهی ثبت نشده. داخل گروه /assistant_chat on را بزنید."
    return text, buttons + ([move] if move else []) + [[("خانه", "ap:home")]]


def chat(conn, chat_id):
    s = identity.settings(conn, chat_id)
    pick = [[(("✓ " if s["identity"] == value else "") + title, f"ap:id:{chat_id}:{value}")]
            for value, title in LABELS.items()]
    toggle = [("خاموش کردن گروه" if s["enabled"] else "روشن کردن گروه",
               f"ap:on:{chat_id}:{int(not s['enabled'])}")]
    on = persona.auto(conn, chat_id)
    toggle += [(f"پاسخ خودکار اعضا: {'روشن' if on else 'خاموش'}", f"ap:auto:{chat_id}:{int(not on)}")]
    return (f"گروه {chat_id}\nوضعیت: {'روشن' if s['enabled'] else 'خاموش'}\nهویت: {LABELS[s['identity']]}",
            [[b] for b in toggle] + pick + [[("بازگشت", "ap:chats:0"), ("خانه", "ap:home")]])


def queue(conn):
    rows = pending(conn)[:5]
    text = "\n\n".join(f"#{i} | {'پی‌وی ' + str(c - replies.DM) if c > replies.DM // 2 else 'گروه ' + str(c)}\n{d[:500]}" for i, c, d in rows) or "صف خالی است."
    buttons = [[(f"✅ ارسال #{i}", f"as:ok:{i}"), (f"❌ رد #{i}", f"as:no:{i}")] for i, _, _ in rows]
    return text, buttons + [[("تازه‌سازی", "ap:queue"), ("خانه", "ap:home")]]


def route(conn, actor, data, has_account):
    """صفحهٔ بعدی و تغییر لازم؛ دادهٔ نامعتبر ValueError."""
    _, action, *args = data.split(":")
    if action == "home":
        return home(conn, has_account)
    if action == "ask":
        return ("دستیار خاموش شود؟ کتابخانه و بکاپ ادامه می‌دهند.",
                [[("بله، خاموش شود", "ap:mod:0"), ("بازگشت", "ap:home")]])
    if action == "mod":
        subsystem_manager.set_enabled(conn, "assistant", args[0] == "1")
        return home(conn, has_account)
    if action == "chats":
        return chats(conn, int(args[0]))
    if action == "help":
        return help_page(*args)
    if action == "queue":
        return queue(conn)
    chat_id = int(args[0])
    if action == "on":
        identity.change(conn, actor, chat_id, enabled=args[1] == "1")
    elif action == "auto":
        persona.set_auto(conn, chat_id, args[1] == "1")
    elif action == "id":
        identity.change(conn, actor, chat_id, identity=args[1])
    elif action != "chat":
        raise ValueError(data)
    return chat(conn, chat_id)


def register(bot, types, cfg, conn, lock, has_account):
    def markup(rows):
        keyboard = types.InlineKeyboardMarkup(row_width=2)
        for row in rows:
            keyboard.row(*[types.InlineKeyboardButton(t, callback_data=d) for t, d in row])
        return keyboard

    @bot.message_handler(commands=["assistant"], chat_types=["private"],
                         func=lambda m: m.chat.type == "private" and subsystem_manager.is_owner(cfg, m.from_user.id))
    def open_panel(m):
        with lock:
            text, rows = home(conn, has_account)
        bot.send_message(m.chat.id, text, reply_markup=markup(rows))

    @bot.message_handler(content_types=["text"], chat_types=["private"],
                         func=lambda m: m.text == menu.ASSISTANT and subsystem_manager.is_owner(cfg, m.from_user.id))
    def open_from_menu(m):
        open_panel(m)

    @bot.callback_query_handler(func=lambda c: (c.data or "").startswith("ap:"))
    def press(c):
        if c.message is None or c.message.chat.type != "private" \
                or not subsystem_manager.is_owner(cfg, c.from_user.id):
            return bot.answer_callback_query(c.id, "فقط مالک.")
        try:
            with lock:
                text, rows = route(conn, c.from_user.id, c.data, has_account)
        except (ValueError, IndexError):
            return bot.answer_callback_query(c.id, "دکمه منقضی است. /assistant را بزنید.")
        bot.answer_callback_query(c.id)
        try:
            bot.edit_message_text(text, c.message.chat.id, c.message.message_id, reply_markup=markup(rows))
        except Exception as error:  # «تغییری نکرده»
            if "not modified" not in str(error):
                raise
