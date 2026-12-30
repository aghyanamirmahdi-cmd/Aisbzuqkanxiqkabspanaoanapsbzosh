"""هشتگ‌ها و قانون «هشتگ → پوشه» که مدیر تعیین می‌کند."""
import re

from . import catalog, links
from .search import norm

_TAG = re.compile(r"#([\w\u200c]+)")


def key(tag) -> str:
    """#قلب_و_عروق، «قلب و عروق» و #قلب‌و‌عروق یکی حساب می‌شوند."""
    return norm(tag.lstrip("#").replace("_", " ")).replace(" ", "")


def extract(text) -> str:
    return " ".join(dict.fromkeys(_TAG.findall(links.clean(text))))[:500]


def title_from(text) -> str:
    for line in links.clean(text).split("\n"):
        line = " ".join(_TAG.sub("", line).split())
        if re.search(r"\w", line):
            return line
    return ""


def set_rule(conn, actor, tag, folder_id=None):
    """folder_id=None قانون را حذف می‌کند."""
    name = key(tag)
    if not name:
        raise ValueError("هشتگ خالی است")
    with conn:
        if folder_id is None:
            conn.execute("DELETE FROM tag_rules WHERE tag=?", (name,))
            uid = None
        else:
            uid = catalog._path(conn, folder_id)[0][1]
            conn.execute("INSERT OR REPLACE INTO tag_rules VALUES(?,?)", (name, folder_id))
        catalog._audit(conn, actor, "tag.rule", name, folder=uid)


def folder_for(conn, tags, default):
    """پوشهٔ اولین هشتگی که قانون فعال دارد؛ وگرنه پوشهٔ پیش‌فرض."""
    for tag in tags.split():
        row = conn.execute("SELECT node_id FROM tag_rules WHERE tag=?", (key(tag),)).fetchone()
        if row:
            try:
                catalog._path(conn, row[0])
                return row[0]
            except LookupError:
                continue
    return default


def listing(conn) -> str:
    rows = conn.execute("SELECT t.tag,n.id,n.title FROM tag_rules t JOIN nodes n ON n.id=t.node_id ORDER BY n.id")
    return "\n".join(f"#{t} → {i} {title}" for t, i, title in rows) or "قانونی نداریم."
