"""تنظیمات پاسخ‌دهی که با حرف مالک عوض می‌شوند، و بررسی آن‌ها هنگام پاسخ.

گروه: روشن/خاموش، خودکار یا با تأیید، هویت، و «فقط به این افراد». پی‌وی اکانت: حالت هر شخص.
"""
from .. import subsystem_manager
from . import identity, persona, quota


def allowed(conn, chat_id, user_id) -> bool:
    """فهرست خالی یعنی همه."""
    ids = [r[0] for r in conn.execute("SELECT user_id FROM assistant_allow WHERE chat_id=?", (chat_id,))]
    return not ids or user_id in ids


def dm_mode(conn, user_id) -> str:
    """'auto'، 'off' یا '' (تابع /dm)."""
    row = conn.execute("SELECT mode FROM assistant_people WHERE user_id=?", (user_id,)).fetchone()
    return row[0] if row else ""


def blocked(conn, user_id) -> bool:
    """«جواب فلانی رو نده»: نه در پی‌وی و نه در گروه‌ها."""
    return dm_mode(conn, user_id) == "off"


def _dm(conn, value):
    conn.execute("INSERT OR REPLACE INTO assistant_meta VALUES('dm',?)", (value,))


def dm_off(conn):
    with conn:
        _dm(conn, "off")
        conn.execute("DELETE FROM assistant_people WHERE mode='auto'")  # «جواب نده»ها می‌مانند


def apply(conn, actor, d):
    action = d["action"]
    if action == "power":
        return subsystem_manager.set_enabled(conn, "assistant", d["kind"] == "روشن")
    if action == "stop_all":
        for (chat,) in conn.execute("SELECT chat_id FROM assistant_chats WHERE enabled=1").fetchall():
            identity.change(conn, actor, chat, enabled=False)
        with conn:
            conn.execute("DELETE FROM assistant_auto")
        return dm_off(conn)
    if action == "dm_all":
        with conn:
            return _dm(conn, "on")
    chat = d["to_chat"]["id"]
    if action in ("dm_on", "dm_only", "dm_stop"):
        with conn:
            if action == "dm_only":
                _dm(conn, "off")
                conn.execute("DELETE FROM assistant_people WHERE mode='auto'")
            conn.execute("INSERT OR REPLACE INTO assistant_people VALUES(?,?,?)",
                         (chat, d["to_chat"]["name"], "off" if action == "dm_stop" else "auto"))
        return
    if action == "group_off":
        identity.change(conn, actor, chat, enabled=False)
        return persona.set_auto(conn, chat, False)
    if action == "group_identity":
        return identity.change(conn, actor, chat, identity="bot_account" if d["kind"] == "ربات" else "user_account")
    # روشن کردن پاسخ به اعضا
    current = identity.settings(conn, chat)["identity"]
    identity.change(conn, actor, chat, enabled=True, identity="user_account" if current == "manual" else current)
    if action == "group_on":
        persona.set_auto(conn, chat, d.get("kind") != "draft")
    else:
        persona.set_auto(conn, chat, True)
    with conn:
        if action in ("group_only", "group_all"):
            conn.execute("DELETE FROM assistant_allow WHERE chat_id=?", (chat,))
        if action == "group_only" or (action == "group_also" and conn.execute(
                "SELECT 1 FROM assistant_allow WHERE chat_id=?", (chat,)).fetchone()):
            conn.execute("DELETE FROM assistant_people WHERE user_id=? AND mode='off'", (d["member"]["id"],))
            conn.execute("INSERT OR REPLACE INTO assistant_allow VALUES(?,?,?)",
                         (chat, d["member"]["id"], d["member"]["name"]))


def describe(d) -> str:
    action = d["action"]
    if action == "dm_all":
        return "برای پی‌وی همه پیش‌نویس بسازم؛ ارسال فقط با تأیید شما."
    name = d["to_chat"]["name"]
    if action in ("dm_on", "dm_only"):
        only = "فقط به او (بقیهٔ پی‌وی‌ها خاموش): " if action == "dm_only" else ""
        return f"{only}از اکانت شما به پی‌وی «{name}» خودکار جواب بدهم."
    if action == "group_identity":
        return f"در «{name}» با {'ربات' if d['kind'] == 'ربات' else 'اکانت شما'} جواب بدهم."
    who = d.get("member", {}).get("name")
    target = (f"فقط به «{who}»" if action == "group_only" else f"به «{who}» هم" if action == "group_also"
              else "به همهٔ اعضا")
    how = "پیش‌نویس با تأیید شما" if d.get("kind") == "draft" else "خودکار"
    return f"در «{name}» {target} جواب بدهم ({how}).\nوقتی اسمم را صدا بزنند، تگ کنند یا ریپلای بزنند."


WARNING = ("\n⚠️ جواب‌های خودکار بدون تأیید تک‌تک از طرف شما می‌روند و ممکن است از دانش و سبک ذخیره‌شده استفاده کنند. "
           "موضوع‌های حساس و نامطمئن همچنان برای تأیید می‌آیند.")


def report(conn, names) -> str:
    """names: {شناسهٔ گروه: اسم}."""
    lines = [f"دستیار: {'روشن' if subsystem_manager.enabled(conn, 'assistant') else 'خاموش'}"]
    for (chat,) in conn.execute("SELECT chat_id FROM assistant_chats WHERE enabled=1").fetchall():
        only = [r[0] for r in conn.execute("SELECT name FROM assistant_allow WHERE chat_id=?", (chat,))]
        lines.append(f"• گروه {names.get(chat, chat)}: {'خودکار' if persona.auto(conn, chat) else 'با تأیید'}، "
                     + ("فقط " + "، ".join(only) if only else "همه")
                     + ("، با ربات" if identity.settings(conn, chat)["identity"] == "bot_account" else ""))
    row = conn.execute("SELECT value FROM assistant_meta WHERE key='dm'").fetchone()
    lines.append("پی‌وی بقیه: " + ("پیش‌نویس با تأیید" if row and row[0] == "on" else "خاموش"))
    for name, mode in conn.execute("SELECT name,mode FROM assistant_people ORDER BY name"):
        lines.append(f"• پی‌وی {name}: خودکار" if mode == "auto" else f"• {name}: جواب نده (پی‌وی و گروه‌ها)")
    lines.append(f"درخواست AI امروز برای دیگران: {quota.used(conn)} از {quota.limit(conn)} (/ai_limit)")
    return "\n".join(lines)
