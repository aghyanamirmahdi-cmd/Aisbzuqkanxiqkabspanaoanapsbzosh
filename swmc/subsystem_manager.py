"""روشن/خاموش مستقل کتابخانه و دستیار. بکاپ عمداً کلید ندارد و همیشه فعال است."""
import time

NAMES = {"library": "کتابخانه", "assistant": "دستیار"}
COMMANDS = {f"{name}_{state}": (name, state == "on") for name in NAMES for state in ("on", "off")}
OFF_NOTICE = "کتابخانه موقتاً خاموش است."


def enabled(conn, name) -> bool:
    if name not in NAMES:
        raise ValueError(name)
    row = conn.execute("SELECT enabled FROM modules WHERE name=?", (name,)).fetchone()
    return bool(row[0]) if row else name == "library"  # دستیار تا دستور مالک خاموش است


def set_enabled(conn, name, value):
    if name not in NAMES:
        raise ValueError(name)
    with conn:
        conn.execute("INSERT INTO modules VALUES(?,?,?) ON CONFLICT(name) DO UPDATE SET "
                     "enabled=excluded.enabled, updated_at=excluded.updated_at", (name, int(value), time.time()))


def report(conn) -> str:
    lines = [f"{'🟢' if enabled(conn, n) else '🔴'} {title}" for n, title in NAMES.items()]
    return "\n".join(lines + ["🟢 بکاپ (مستقل)"])


def is_owner(cfg, user_id) -> bool:
    """OWNER_ID؛ اگر خالی باشد فقط وقتی تنها یک ادمین هست."""
    owner = getattr(cfg, "owner_id", 0) or (next(iter(cfg.admin_ids)) if len(cfg.admin_ids) == 1 else 0)
    return bool(owner) and user_id == owner


def register(bot, types, cfg, conn, lock):
    """باید پیش از همهٔ دستگیره‌ها ثبت شود."""

    def command(m):
        first = (m.text or "").split()[:1]
        return first[0][1:].split("@")[0] if first and first[0].startswith("/") else ""

    def mine(m):
        return m.chat.type == "private" and is_owner(cfg, m.from_user.id)

    def view():
        markup = types.InlineKeyboardMarkup(row_width=1)
        for name, title in NAMES.items():
            on = enabled(conn, name)
            markup.add(types.InlineKeyboardButton(f"{'خاموش' if on else 'روشن'} کردن {title}",
                                                  callback_data=f"md:{name}:{int(not on)}"))
        return report(conn), markup

    @bot.message_handler(commands=["modules", *COMMANDS], func=mine)
    def control(m):
        with lock:
            if command(m) in COMMANDS:
                set_enabled(conn, *COMMANDS[command(m)])
            text, markup = view()
        bot.send_message(m.chat.id, text, reply_markup=markup)

    @bot.callback_query_handler(func=lambda c: (c.data or "").startswith("md:"))
    def button(c):
        if c.message is None or c.message.chat.type != "private" or not is_owner(cfg, c.from_user.id):
            return bot.answer_callback_query(c.id, "فقط مالک.")
        _, name, value = c.data.split(":")
        with lock:
            set_enabled(conn, name, value == "1")
            text, markup = view()
        bot.answer_callback_query(c.id)
        bot.edit_message_text(text, c.message.chat.id, c.message.message_id, reply_markup=markup)

    def off():
        with lock:
            return not enabled(conn, "library")

    kinds = ["text", "document", "video", "video_note", "animation", "audio", "voice",
             "photo", "sticker", "contact", "location"]

    # خاموش یعنی ساکت: هیچ پاسخی از کتابخانه. فقط /start مالک دکمهٔ دستیار را می‌دهد.
    @bot.message_handler(content_types=kinds, func=lambda m: off())
    def library_off_message(m):
        if mine(m) and (m.text or "").split()[:1] == ["/start"]:
            from . import menu

            markup = types.ReplyKeyboardMarkup(resize_keyboard=True)
            markup.row(types.KeyboardButton(menu.ASSISTANT))
            bot.send_message(m.chat.id, "دستیار آماده است.", reply_markup=markup)

    @bot.callback_query_handler(func=lambda c: off())
    def library_off_button(c):
        bot.answer_callback_query(c.id)  # فقط چرخش دکمه بسته شود
