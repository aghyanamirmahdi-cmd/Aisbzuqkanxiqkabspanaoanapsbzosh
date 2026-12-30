"""تکراری‌ها (بر اساس SHA-256) و بررسی سلامت دو نسخهٔ آرشیو."""
import hashlib


def duplicates(conn, rid) -> list:
    return [r[0] for r in conn.execute(
        "SELECT o.id FROM resources r JOIN resources o ON o.sha256=r.sha256 AND o.id!=r.id "
        "WHERE r.id=? AND o.deleted_at IS NULL ORDER BY o.id", (rid,))]


def request(conn, rid=None) -> int:
    """rid=None: همهٔ منابع تأییدشده. با rid، منبع آسیب‌دیده هم دوباره بررسی می‌شود."""
    complete = ("SELECT resource_id FROM archive_objects WHERE manifest_message_id IS NOT NULL "
                "GROUP BY resource_id HAVING COUNT(*)=2")  # بدون دو مانیفست هرگز VERIFIED نمی‌شود
    sql = f"SELECT resource_id FROM ingestion_jobs WHERE resource_id IN ({complete}) AND "
    if rid is None:
        ids = [r[0] for r in conn.execute(sql + "state='VERIFIED'")]
    else:
        ids = [r[0] for r in conn.execute(sql + "state IN ('VERIFIED','MANUAL_REVIEW') AND resource_id=?", (rid,))]
    with conn:
        conn.executemany("INSERT OR REPLACE INTO checks VALUES(?,NULL,NULL)", [(i,) for i in ids])
    return len(ids)


async def serve(conn, client):
    """در هر دور یک منبع. خطای شبکه نتیجه‌ای ثبت نمی‌کند تا دوباره امتحان شود."""
    row = conn.execute("SELECT resource_id FROM checks WHERE result IS NULL LIMIT 1").fetchone()
    if not row:
        return
    rid = row[0]
    expected = conn.execute("SELECT sha256 FROM resources WHERE id=?", (rid,)).fetchone()[0]
    bad = []
    for role, chat, message_id in conn.execute(
            "SELECT role,chat_id,message_id FROM archive_objects WHERE resource_id=? ORDER BY role", (rid,)).fetchall():
        message = await client.get_messages(chat, ids=message_id)
        ok = message is not None and message.file is not None
        if ok:
            digest = hashlib.sha256()
            async for chunk in client.iter_download(message.media):
                digest.update(chunk)
            ok = digest.hexdigest() == expected
        with conn:
            conn.execute("UPDATE archive_objects SET status=?, failure_reason=? WHERE resource_id=? AND role=?",
                         ("verified" if ok else "damaged", None if ok else "نبود یا مغایرت هش", rid, role))
        if not ok:
            bad.append(role)
    result = "ok" if not bad else "damaged: " + ",".join(bad)
    with conn:
        conn.execute("UPDATE checks SET result=?, checked_at=CURRENT_TIMESTAMP WHERE resource_id=?", (result, rid))
        if bad:
            conn.execute("UPDATE ingestion_jobs SET state='MANUAL_REVIEW', error=? WHERE resource_id=?", (result, rid))
        else:
            conn.execute("UPDATE ingestion_jobs SET state='VERIFIED', error=NULL WHERE resource_id=?", (rid,))
