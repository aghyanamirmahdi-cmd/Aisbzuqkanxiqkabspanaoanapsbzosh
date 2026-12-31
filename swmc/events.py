"""هر ردیف audit_logs به‌صورت پیام در هر دو آرشیو ثبت می‌شود.

پیام: خلاصهٔ خوانا، و زیر آن داده‌های بازسازی در یک نقل‌قولِ جمع‌شده.
دو خط آخر همیشه «نشانه» و JSON است (پیام‌های قدیمی هم همین‌طورند).
"""
import json

PREFIX = "swmc-event:v1\n"
LABELS = {"folder.add": "📁 پوشهٔ تازه", "folder.delete": "🗑 حذف پوشه", "folder.restore": "♻️ بازگردانی پوشه",
          "folder.rename": "✏️ تغییر نام پوشه", "folder.move": "↪️ انتقال پوشه", "resource.add": "📥 فایل تازه",
          "resource.move": "↪️ انتقال فایل", "resource.title": "✏️ نام فایل", "resource.keywords": "🔤 کلیدواژه‌ها",
          "resource.publish_status": "📢 وضعیت انتشار", "resource.rights_status": "📜 مجوز",
          "resource.premium": "⭐ ویژه", "resource.author": "👤 نویسنده", "resource.university": "🎓 دانشگاه"}


def parse(text):
    """(نشانه، JSON خام) یا None."""
    lines = str(text).rsplit("\n", 2)
    if len(lines) < 2 or not lines[-2].startswith(("swmc-event:", "swmc-manifest:")):
        return None
    return lines[-2], lines[-1]


def compose(header, marker, payload):
    """(متن، entities). بخش فنی جمع‌شده نمایش داده می‌شود."""
    technical = f"{marker}\n{payload}"
    text = f"{header}\n\n{technical}"
    try:
        from telethon.tl.types import MessageEntityBlockquote
    except ImportError:
        return text, None
    size = lambda part: len(part.encode("utf-16-le")) // 2  # واحد طول در تلگرام
    return text, [MessageEntityBlockquote(offset=size(header) + 2, length=size(technical), collapsed=True)]


def describe(conn, action, target, details) -> str:
    lines = [LABELS.get(action, "⚙️ " + action)]
    table = "nodes" if action.startswith("folder.") else "resources" if action.startswith("resource.") else None
    if table:
        row = conn.execute(f"SELECT title FROM {table} WHERE uuid=?", (target,)).fetchone()
        if row:
            lines.append(row[0][:100])
    if action == "resource.move":
        row = conn.execute("SELECT title FROM nodes WHERE uuid=?", (details.get("folder"),)).fetchone()
        if row:
            lines.append(f"→ 📁 {row[0]}")
    elif action == "resource.keywords":
        words = str(details.get("value", "")).split()
        lines.append("، ".join(w.replace("_", " ") for w in words[:6]))
    elif action in ("resource.publish_status", "resource.university", "resource.author"):
        lines.append(f"→ {details.get('value', '')}")
    return "\n".join(line for line in lines if line)


async def publish(conn, client, chat_ids, limit=20):
    for chat in chat_ids:
        rows = conn.execute(
            "SELECT id,created_at,actor_id,action,target_uuid,details FROM audit_logs a WHERE NOT EXISTS "
            "(SELECT 1 FROM event_outbox o WHERE o.audit_id=a.id AND o.chat_id=?) ORDER BY id LIMIT ?",
            (chat, limit)).fetchall()
        for i, at, actor, action, target, details in rows:
            data = {"id": i, "at": at, "actor": actor, "action": action, "target": target,
                    "details": json.loads(details)}
            text, entities = compose(describe(conn, action, target, data["details"]), PREFIX.strip(),
                                     json.dumps(data, ensure_ascii=False))
            sent = await client.send_message(chat, text, formatting_entities=entities, parse_mode=None,
                                             link_preview=False, silent=True)
            with conn:
                conn.execute("INSERT INTO event_outbox VALUES(?,?,?)", (i, chat, sent.id))
