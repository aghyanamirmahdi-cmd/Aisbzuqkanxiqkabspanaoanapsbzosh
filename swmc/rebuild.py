"""بازسازی کاتالوگ از رویدادها و مانیفست‌های دو آرشیو، وقتی هیچ Snapshot سالمی نیست.

    python -m swmc.rebuild      (ربات خاموش؛ فقط روی دیتابیس خالی)
"""
import asyncio
import json
import sys

from . import backup, config, db, events, media, tg_user


async def collect(client, chats):
    """chats = {'primary': id, 'backup': id}. خرابی یک آرشیو مانع دیگری نیست."""
    found, manifests, failed = {}, {}, []
    for role, chat in chats.items():
        try:
            async for m in client.iter_messages(chat, limit=None, reverse=True):
                text = m.message or ""
                if not m.out or not text.startswith(("swmc-event:", "swmc-manifest:")):
                    continue
                try:
                    data = json.loads(text.split("\n", 1)[1])
                    if text.startswith(events.PREFIX):
                        key = json.dumps(data, sort_keys=True, ensure_ascii=False)
                        entry = found.setdefault(key, (data, {}))
                        entry[1][chat] = m.id
                    elif data["archive_role"] == role:
                        manifests.setdefault(data["resource_uuid"], {})[role] = (chat, m.id, data)
                except (ValueError, KeyError, IndexError):
                    continue
        except Exception as error:
            failed.append(f"{role}: {type(error).__name__}")
    ordered = sorted(found.values(), key=lambda e: (e[0]["at"], e[0]["id"]))
    return ordered, manifests, failed


def _one(conn, table, uid):
    row = conn.execute(f"SELECT id FROM {table} WHERE uuid=?", (uid,)).fetchone()
    return row[0] if row else None


def apply(conn, ordered, manifests) -> int:
    """همه در یک تراکنش. تعداد رویدادهای اعمال‌نشده را برمی‌گرداند."""
    if backup.has_content(conn):
        raise RuntimeError("دیتابیس خالی نیست")
    skipped = 0
    with conn:
        for event, seen in ordered:
            action, uid, d = event["action"], event["target"], event["details"]
            done = True
            if action == "folder.add":
                parent = _one(conn, "nodes", d["parent"]) if d["parent"] else None
                done = not d["parent"] or parent is not None
                if done:
                    conn.execute("INSERT OR IGNORE INTO nodes(uuid,parent_id,title) VALUES(?,?,?)",
                                 (uid, parent, d["title"]))
            elif action in ("folder.delete", "folder.restore"):
                done = conn.execute(
                    "UPDATE nodes SET deleted_at=? WHERE uuid=?",
                    (event["at"] if action == "folder.delete" else None, uid)).rowcount > 0
            elif action == "resource.add":
                node, copies = _one(conn, "nodes", d["folder"]), manifests.get(uid)
                done = node is not None and bool(copies) and not media.is_video(d.get("mime_type"), d.get("file_name"))
                if done and _one(conn, "resources", uid) is None:
                    m = next(iter(copies.values()))[2]
                    rid = conn.execute(
                        "INSERT INTO resources(uuid,node_id,title,file_name,mime_type,size_bytes,sha256,created_at,tags) "
                        "VALUES(?,?,?,?,?,?,?,?,?)",
                        (uid, node, m["title"], m["file_name"], m["mime_type"], m["size_bytes"], m["sha256"],
                         m["created_at"], d.get("tags", ""))).lastrowid
                    for role, (chat, manifest_id, data) in copies.items():
                        conn.execute("INSERT INTO archive_objects(resource_id,role,chat_id,message_id,"
                                     "manifest_message_id,status) VALUES(?,?,?,?,?,'saved')",
                                     (rid, role, chat, data["file_message_id"], manifest_id))
                    conn.execute("INSERT INTO ingestion_jobs(idempotency_key,resource_id,state) "
                                 "VALUES(?,?,'PENDING_ARCHIVE')", (f"rebuild:{uid}", rid))
            elif action in ("resource.rights_status", "resource.publish_status", "resource.premium", "resource.title", "resource.bare", "resource.keywords",
                            "resource.author", "resource.university", "resource.year", "resource.language",
                            "resource.resource_type", "resource.supersedes_uuid", "resource.recheck"):
                column = action.split(".")[1]
                done = conn.execute(f"UPDATE resources SET {column}=? WHERE uuid=?",
                                    (d["value"], uid)).rowcount > 0
            elif action == "folder.rename":
                done = conn.execute("UPDATE nodes SET title=? WHERE uuid=?", (d["title"], uid)).rowcount > 0
            elif action == "folder.move":
                parent = _one(conn, "nodes", d["parent"]) if d["parent"] else None
                done = (not d["parent"] or parent is not None) and \
                    conn.execute("UPDATE nodes SET parent_id=? WHERE uuid=?", (parent, uid)).rowcount > 0
            elif action == "user.entitlement":
                conn.execute("INSERT OR REPLACE INTO entitlements VALUES(?,?)", (int(uid), d["until"]))
            elif action in ("folder.admin_add", "folder.admin_remove"):
                node = _one(conn, "nodes", uid)
                done = node is not None
                if done:
                    sql = ("INSERT OR IGNORE INTO folder_admins VALUES(?,?)" if action == "folder.admin_add"
                           else "DELETE FROM folder_admins WHERE user_id=? AND node_id=?")
                    conn.execute(sql, (d["user"], node))
            elif action == "resource.move":
                node = _one(conn, "nodes", d["folder"])
                done = node is not None and conn.execute(
                    "UPDATE resources SET node_id=? WHERE uuid=?", (node, uid)).rowcount > 0
            elif action == "tag.rule":
                if d["folder"] is None:
                    conn.execute("DELETE FROM tag_rules WHERE tag=?", (uid,))
                else:
                    node = _one(conn, "nodes", d["folder"])
                    done = node is not None
                    if done:
                        conn.execute("INSERT OR REPLACE INTO tag_rules VALUES(?,?)", (uid, node))
            elif action == "lexicon.add":
                conn.execute("INSERT OR REPLACE INTO synonyms VALUES(?,?)", (uid, d["concept"]))
                conn.execute("INSERT OR IGNORE INTO synonyms VALUES(?,?)", (d["other"], d["concept"]))
            elif action == "rights.record":
                conn.execute("INSERT INTO rights_records(resource_uuid,origin,may_distribute,expires_on,created_at) "
                             "VALUES(?,?,?,?,?)", (uid, d["origin"], d["may_distribute"], d["expires_on"], event["at"]))
            elif action == "plan.set":
                conn.execute("INSERT OR REPLACE INTO plans VALUES(?,?,?,?)", (uid, d["days"], d["price"], d["title"]))
            elif action == "lexicon.remove":
                conn.execute("DELETE FROM synonyms WHERE term=?", (uid,))
            skipped += not done
            audit_id = conn.execute(
                "INSERT INTO audit_logs(actor_id,action,target_uuid,details,created_at) VALUES(?,?,?,?,?)",
                (event["actor"], action, uid, json.dumps(d, ensure_ascii=False), event["at"])).lastrowid
            for chat, message_id in seen.items():
                conn.execute("INSERT INTO event_outbox VALUES(?,?,?)", (audit_id, chat, message_id))
    return skipped


async def _main():
    cfg = config.load()
    chats = {"primary": cfg.chats["ARCHIVE_PRIMARY_CHAT_ID"], "backup": cfg.chats["ARCHIVE_BACKUP_CHAT_ID"]}
    client = tg_user.make_client(cfg)
    conn = db.connect(cfg.db_path)
    db.migrate(conn)
    await client.connect()
    try:
        if not await client.is_user_authorized():
            raise RuntimeError("ابتدا python -m swmc.tg_user login")
        await client.get_dialogs()
        ordered, manifests, failed = await collect(client, chats)
        skipped = apply(conn, ordered, manifests)
        print(f"رویداد: {len(ordered)}، اعمال‌نشده: {skipped}، آرشیو خوانده‌نشده: {failed or 'هیچ'}")
    finally:
        await client.disconnect()
        conn.close()


if __name__ == "__main__":
    if sys.argv[1:]:
        sys.exit("usage: python -m swmc.rebuild")
    from dotenv import load_dotenv

    load_dotenv()
    asyncio.run(_main())
