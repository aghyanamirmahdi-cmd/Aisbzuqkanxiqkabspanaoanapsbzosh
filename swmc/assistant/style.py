"""سبک نوشتاری: نمونه‌هایی که مالک خودش می‌افزاید. یادگیری خودکار از گروه در group.py است."""
import re

from .. import subsystem_manager

KEEP, USE, LENGTH = 20, 8, 500
SENSITIVE = re.compile(r"\d{7,}|@\w+|https?://|t\.me/")


def add(conn, text) -> str:
    text = text.strip()[:LENGTH]
    if not text:
        return "متن نمونه را بعد از فرمان بنویسید: /style_add متن"
    if SENSITIVE.search(text):
        return "ذخیره نشد: نمونه نباید شماره، آیدی یا لینک داشته باشد."
    with conn:
        if conn.execute("SELECT COUNT(*) FROM assistant_style").fetchone()[0] >= KEEP:
            return f"حداکثر {KEEP} نمونه؛ اول یکی را حذف کنید."
        conn.execute("INSERT OR IGNORE INTO assistant_style(text) VALUES(?)", (text,))
    return "نمونه ذخیره شد."


def samples(conn) -> list:
    return [r[0] for r in conn.execute("SELECT text FROM assistant_style ORDER BY id DESC LIMIT ?", (USE,))]


def delete(conn, number):
    with conn:
        conn.execute("DELETE FROM assistant_style WHERE id=?", (number,))


def view(conn):
    rows = conn.execute("SELECT id,text FROM assistant_style ORDER BY id").fetchall()
    text = "\n".join(f"#{i}: {t[:150]}" for i, t in rows) or "نمونه‌ای ندارید. با /style_add متن اضافه کنید."
    return text[:4000], [(f"🗑 حذف #{i}", f"st:del:{i}") for i, _ in rows]


def register(bot, types, cfg, conn, lock):
    def markup(buttons):
        keyboard = types.InlineKeyboardMarkup(row_width=2)
        keyboard.add(*[types.InlineKeyboardButton(t, callback_data=d) for t, d in buttons])
        return keyboard

    @bot.message_handler(commands=["style", "style_add"], chat_types=["private"],
                         func=lambda m: m.chat.type == "private" and subsystem_manager.is_owner(cfg, m.from_user.id))
    def command(m):
        head, _, rest = m.text.partition(" ")
        with lock:
            if head.startswith("/style_add"):
                return bot.send_message(m.chat.id, add(conn, rest))
            text, buttons = view(conn)
        bot.send_message(m.chat.id, text, reply_markup=markup(buttons))

    @bot.callback_query_handler(func=lambda c: (c.data or "").startswith("st:del:"))
    def remove(c):
        if c.message is None or not subsystem_manager.is_owner(cfg, c.from_user.id):
            return bot.answer_callback_query(c.id, "فقط مالک.")
        with lock:
            delete(conn, c.data.rsplit(":", 1)[1])
            text, buttons = view(conn)
        bot.answer_callback_query(c.id, "حذف شد.")
        bot.edit_message_text(text, c.message.chat.id, c.message.message_id, reply_markup=markup(buttons))
