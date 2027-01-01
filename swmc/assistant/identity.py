"""تنظیمات هر گفت‌وگو و ارسال فقط با هویت انتخاب‌شده (بدون fallback)."""
import time

from .. import catalog, subsystem_manager

IDENTITIES = {"user": "user_account", "bot": "bot_account", "manual": "manual"}


class SendRefused(Exception):
    pass


def settings(conn, chat_id) -> dict:
    row = conn.execute("SELECT identity,enabled FROM assistant_chats WHERE chat_id=?", (chat_id,)).fetchone()
    return {"identity": row[0] if row else "user_account", "enabled": bool(row and row[1])}


def change(conn, actor, chat_id, identity=None, enabled=None):
    new = settings(conn, chat_id)
    if identity is not None:
        if identity not in IDENTITIES.values():
            raise ValueError(identity)
        new["identity"] = identity
    if enabled is not None:
        new["enabled"] = bool(enabled)
    with conn:
        conn.execute("INSERT OR REPLACE INTO assistant_chats VALUES(?,?,?)",
                     (chat_id, new["identity"], int(new["enabled"])))
        catalog._audit(conn, actor, "assistant.chat", str(chat_id),
                       value=f"{new['identity']} enabled={int(new['enabled'])}")


def send(conn, lock, senders, chat_id, reply_to, text) -> int:
    """senders: {هویت: تابع(chat_id, text, reply_to) -> message_id}. هر پیام ورودی حداکثر یک پاسخ."""
    with lock:
        chat = settings(conn, chat_id)
        if not subsystem_manager.enabled(conn, "assistant") or not chat["enabled"]:
            raise SendRefused("off")
        if chat["identity"] == "manual":
            raise SendRefused("manual")
        sender = senders.get(chat["identity"])
        if sender is None:
            raise SendRefused(f"unavailable:{chat['identity']}")
        with conn:  # ثبت پیش از ارسال: خطا باعث ارسال دوباره نمی‌شود
            claimed = conn.execute("INSERT OR IGNORE INTO assistant_sent VALUES(?,?,NULL,?)",
                                   (chat_id, reply_to, time.time())).rowcount
        if not claimed:
            raise SendRefused("duplicate")
    try:
        sent = sender(chat_id, text, reply_to)
    except SendRefused:
        raise
    except Exception as error:  # خطای تلگرام: اعلام می‌شود، دوباره ارسال نمی‌شود
        raise SendRefused(f"error:{type(error).__name__}") from None
    with lock, conn:
        conn.execute("UPDATE assistant_sent SET message_id=? WHERE chat_id=? AND reply_to=?",
                     (sent, chat_id, reply_to))
    return sent


def own_message(conn, chat_id, message_id) -> bool:
    return conn.execute("SELECT 1 FROM assistant_sent WHERE chat_id=? AND message_id=?",
                        (chat_id, message_id)).fetchone() is not None
