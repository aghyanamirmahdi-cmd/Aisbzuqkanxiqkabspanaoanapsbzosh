"""پنل دکمه‌ای مالک: /assistant در چت خصوصی."""
import time

from .. import menu, subsystem_manager
from . import identity, persona, replies

PAGE = 6
LABELS = {"user_account": "اکانت اصلی", "bot_account": "ربات", "manual": "دستی"}


def home(conn, has_account):
    on = subsystem_manager.enabled(conn, "assistant")
    waiting = len(pending(conn))
    text = (f"دستیار هوشمند\nوضعیت: {'روشن' if on else 'خاموش'}\n"
            f"اکانت اصلی: {'تنظیم شده' if has_account else 'تنظیم نشده'}\nپاسخ: فقط با تأیید شما")
    return text, [[("خاموش کردن" if on else "روشن کردن", "ap:ask" if on else "ap:mod:1")],
                  [("گروه‌ها", "ap:chats:0"), (f"صف تأیید ({waiting})", "ap:queue")]]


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
    text = "\n\n".join(f"#{i} | گروه {c}\n{d[:500]}" for i, c, d in rows) or "صف خالی است."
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
