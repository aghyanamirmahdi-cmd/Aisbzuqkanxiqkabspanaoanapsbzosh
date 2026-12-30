"""هر ردیف audit_logs به‌صورت پیام در هر دو آرشیو ثبت می‌شود."""
import json

PREFIX = "swmc-event:v1\n"


async def publish(conn, client, chat_ids, limit=20):
    for chat in chat_ids:
        rows = conn.execute(
            "SELECT id,created_at,actor_id,action,target_uuid,details FROM audit_logs a WHERE NOT EXISTS "
            "(SELECT 1 FROM event_outbox o WHERE o.audit_id=a.id AND o.chat_id=?) ORDER BY id LIMIT ?",
            (chat, limit)).fetchall()
        for i, at, actor, action, target, details in rows:
            data = {"id": i, "at": at, "actor": actor, "action": action, "target": target,
                    "details": json.loads(details)}
            sent = await client.send_message(chat, PREFIX + json.dumps(data, ensure_ascii=False),
                                             parse_mode=None, link_preview=False)
            with conn:
                conn.execute("INSERT INTO event_outbox VALUES(?,?,?)", (i, chat, sent.id))
