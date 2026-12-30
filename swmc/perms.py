"""مدیر پوشه: آپلود، ساخت زیرپوشه و تغییر نام فقط در پوشهٔ خودش و زیرمجموعه‌اش.

مجوز، انتشار، حذف و انتقال فقط با مدیر اصلی است.
"""
from . import catalog


def is_folder_admin(conn, user_id, node_id=None) -> bool:
    """node_id=None یعنی «مدیر دست‌کم یک پوشه است»."""
    mine = {r[0] for r in conn.execute("SELECT node_id FROM folder_admins WHERE user_id=?", (user_id,))}
    if node_id is None:
        return bool(mine)
    try:
        return any(i in mine for i, _ in catalog._path(conn, node_id))
    except LookupError:
        return False


def set_folder_admin(conn, actor, user_id, node_id, enabled: bool):
    with conn:
        uid = catalog._path(conn, node_id)[0][1]
        if enabled:
            conn.execute("INSERT OR IGNORE INTO folder_admins VALUES(?,?)", (user_id, node_id))
        else:
            conn.execute("DELETE FROM folder_admins WHERE user_id=? AND node_id=?", (user_id, node_id))
        catalog._audit(conn, actor, "folder.admin_add" if enabled else "folder.admin_remove", uid, user=user_id)


def listing(conn) -> str:
    rows = conn.execute("SELECT f.user_id,n.id,n.title FROM folder_admins f JOIN nodes n ON n.id=f.node_id "
                        "ORDER BY n.id").fetchall()
    return "\n".join(f"{u} → {i} {t}" for u, i, t in rows) or "مدیر پوشه‌ای نداریم."
