"""جست‌وجوی FTS5 فارسی/انگلیسی، مرتب بر اساس ربط، فقط در منابع قابل‌مشاهده."""
import hashlib

from . import catalog, lexicon
from .search_norm import norm

KINDS = {"pdf": ("📕 PDF", (".pdf",)),
         "slide": ("📊 اسلاید", (".ppt", ".pptx", ".odp", ".key")),
         "video": ("🎬 ویدیو", (".mp4", ".mkv", ".mov", ".avi", ".webm")),
         "audio": ("🎧 صوت", (".mp3", ".m4a", ".ogg", ".wav", ".opus"))}


def _subtree(conn, folder) -> set:
    return {r[0] for r in conn.execute(
        "WITH RECURSIVE t(id) AS (SELECT ? UNION SELECT n.id FROM nodes n JOIN t ON n.parent_id=t.id) "
        "SELECT id FROM t", (folder,))}


def _words(text) -> str:
    """هر دو شکل نیم‌فاصله: «بافت شناسی» و «بافتشناسی»."""
    return " ".join(lexicon.tokens(text) + lexicon.tokens(norm(text)))


def _code(concept) -> str:
    """هر مفهوم یک توکن یکتا."""
    return "c" + lexicon.key(concept).encode().hex()


def refresh(conn, table):
    """نمایهٔ منابع تغییرکرده را می‌سازد؛ با تغییر واژه‌نامهٔ پایه، همه را."""
    mark = hashlib.sha256((lexicon.BASE + lexicon.GLOSSARY).encode()).hexdigest()
    with conn:
        if conn.execute("SELECT lexicon FROM search_meta").fetchone() != (mark,):
            conn.execute("INSERT OR IGNORE INTO search_dirty SELECT id FROM resources")
            conn.execute("DELETE FROM search_meta")
            conn.execute("INSERT INTO search_meta VALUES(?)", (mark,))
        rows = conn.execute("SELECT r.id,r.title,r.file_name,r.tags,r.keywords,r.author,r.university FROM search_dirty d "
                            "JOIN resources r ON r.id=d.resource_id").fetchall()
        for rid, title, name, tags, keywords, author, university in rows:
            keywords = f"{keywords} {author} {university}"
            found = lexicon.concepts(f"{title} {name} {tags} {keywords}", table)
            conn.execute("DELETE FROM search_fts WHERE rowid=?", (rid,))
            conn.execute("INSERT INTO search_fts(rowid,title,name,body,concepts) VALUES(?,?,?,?,?)",
                         (rid, _words(title), _words(f"{name} {tags}"), _words(keywords),
                          " ".join(map(_code, found))))
        conn.execute("DELETE FROM search_dirty")


FILTERS = ("author", "university", "year", "language", "resource_type")


def find(conn, query, limit=20, offset=0, folder=None, kind=None, filters=None):
    """folder: همان پوشه و همهٔ زیرپوشه‌ها؛ kind: کلید KINDS."""
    words = lexicon.tokens(query)
    if not words:
        return []
    table = lexicon.index(conn)
    refresh(conn, table)
    # توکن‌ها فقط حرف و رقم‌اند، پس ورودی کاربر نحو FTS را تغییر نمی‌دهد
    match = "({title name body} : (" + " AND ".join(f'"{w}"*' for w in words) + "))"
    wanted = lexicon.concepts(query, table)
    if wanted:
        match += " OR (concepts : (" + " AND ".join(f'"{_code(c)}"' for c in sorted(wanted)) + "))"
    extra = {k: v for k, v in (filters or {}).items() if k in FILTERS and v}
    rows = conn.execute(
        "SELECT r.id,r.node_id,r.title,r.file_name FROM search_fts f JOIN resources r ON r.id=f.rowid "
        "WHERE search_fts MATCH ? AND r.publish_status='published' "
        + "".join(f"AND r.{k}=? " for k in extra) +  # نام ستون فقط از FILTERS می‌آید
        "ORDER BY bm25(search_fts,10.0,5.0,1.0,3.0), r.id DESC", (match, *extra.values())).fetchall()
    inside = None if folder is None else _subtree(conn, folder)
    seen, visible = {}, []
    for rid, node, title, name in rows:
        if inside is not None and node not in inside:
            continue
        if kind and not name.lower().endswith(KINDS[kind][1]):
            continue
        if node not in seen:
            seen[node] = {r[0] for r in catalog.visible_resources(conn, node)}
        if rid in seen[node]:
            visible.append((rid, title))
            if len(visible) == offset + limit:
                break
    return visible[offset:]
