"""صف تأیید: فهرست صفحه‌بندی‌شده؛ فایل‌های آماده از پیش تیک دارند و با یک دکمه تأیید می‌شوند.

فقط همان چیزی تأیید می‌شود که مدیر دیده است: اگر نام یا پوشه بعد از نمایش عوض شده باشد، رد می‌شود.
"""
from . import catalog, integrity, organize, ui, voice

PAGE, FOLDERS = 10, 20
# آرشیو تأییدشده و بررسی‌شده: پیش‌نویسِ بدون منع حقوقی، یا منتشرشده‌ای که خودکار اصلاح شده (recheck)
_WAITING = ("FROM resources r JOIN ingestion_jobs j ON j.resource_id=r.id AND j.state='VERIFIED' "
            "LEFT JOIN enrich e ON e.resource_id=r.id "
            "WHERE r.deleted_at IS NULL AND (r.publish_status IN ('draft','review') "
            "OR (r.publish_status='published' AND r.recheck=1)) "
            "AND r.rights_status NOT IN ('prohibited','licensed_restricted') "
            "AND NOT EXISTS (SELECT 1 FROM rights_records x WHERE x.resource_uuid=r.uuid AND x.may_distribute=0)")
_state = {}  # مدیر -> صفحه، تیک‌های عوض‌شده و آنچه دیده است


def _user(actor) -> dict:
    return _state.setdefault(actor, {"page": 0, "flip": set(), "seen": {}, "details": False, "all": {}})


def _path(conn, node) -> str:
    try:
        ids = [i for i, _ in catalog._path(conn, node)]
    except LookupError:
        return ""
    return " / ".join(conn.execute("SELECT title FROM nodes WHERE id=?", (i,)).fetchone()[0] for i in ids[::-1])


def _problem(conn, rid) -> str:
    """چرا این منبع از پیش تیک ندارد؛ «» یعنی آماده."""
    title, sha, node, status = conn.execute(
        "SELECT title,sha256,node_id,publish_status FROM resources WHERE id=?", (rid,)).fetchone()
    row = conn.execute("SELECT subject,share FROM enrich WHERE resource_id=?", (rid,)).fetchone()
    if row is None:
        return "هنوز بررسی نشده"
    if status != "published" and sha and conn.execute(
            "SELECT 1 FROM resources WHERE sha256=? AND id!=? AND deleted_at IS NULL "
            "AND (publish_status='published' OR id<?)", (sha, rid, rid)).fetchone():
        return "تکراری"
    if organize.generic(title):
        return "نام نامشخص"
    if conn.execute("SELECT 1 FROM sources WHERE folder_id=?", (node,)).fetchone():
        return "پوشه پیدا نشد"
    if row[0] and row[1] < 50:
        return "حدس ضعیف"
    return ""


def _queue(conn) -> tuple:
    """([(id, عنوان, پوشه, مسیر, وضعیت)] مرتب بر اساس مسیر, تعداد در حال پردازش)."""
    paths, rows, busy = {}, [], 0
    for rid, title, node, status, version in conn.execute(
            f"SELECT r.id,r.title,r.node_id,r.publish_status,e.version {_WAITING}").fetchall():
        if version is None or version < organize.VERSION or (voice.pending(conn, rid) and _problem(conn, rid)):
            busy += 1  # ویسِ نامشخص تا رسیدن متنش نمایش داده نمی‌شود
            continue
        if node not in paths:
            paths[node] = _path(conn, node)
        if paths[node]:
            rows.append((rid, title, node, paths[node], status))
    return sorted(rows, key=lambda r: (r[3], r[0])), busy


def _picked(conn, user) -> list:
    """تیک‌خورده‌های صفحهٔ دیده‌شده که هنوز همان‌اند که نمایش داده شدند."""
    now = {r[0]: (r[1], r[2]) for r in _queue(conn)[0]}
    return [rid for rid, seen in user["seen"].items()
            if now.get(rid) == seen and (not _problem(conn, rid)) != (rid in user["flip"])]


def home(conn, actor, note=""):
    user = _user(actor)
    rows, busy = _queue(conn)
    waiting = f"\n⏳ هنوز در حال پردازش: {busy}" if busy else ""
    if not rows:
        user["seen"] = {}
        return f"{note}موردی برای تأیید نیست.{waiting}", [("🔄 تازه‌سازی", "rv:home")]
    pages = (len(rows) - 1) // PAGE + 1
    page = user["page"] = max(0, min(user["page"], pages - 1))
    shown = rows[page * PAGE:(page + 1) * PAGE]
    user["seen"] = {r[0]: (r[1], r[2]) for r in shown}
    picked = set(_picked(conn, user))
    ready = sum(not _problem(conn, r[0]) for r in rows)
    lines = [f"{note}🗂 در انتظار تأیید: {len(rows)} (آماده: {ready}){waiting}"]
    folder, numbers = None, []
    for n, (rid, title, node, path, status) in enumerate(shown, page * PAGE + 1):
        if node != folder:
            folder = node
            lines.append(f"\n📁 {path[-80:]}")
        mark = "✅" if rid in picked else "▫️"
        problem = _problem(conn, rid)
        flags = (" 🔄منتشرشده" if status == "published" else "") + (f" ⚠️{problem}" if problem else "")
        lines.append(f"{mark} {n}. {title[:90]}{flags}")
        numbers.append((f"🔍 {n}" if user["details"] else f"{mark} {n}", f"rv:{'i' if user['details'] else 't'}:{rid}"))
    buttons = [numbers[i:i + 5] for i in range(0, len(numbers), 5)]
    nav = [("◀️", f"rv:p:{(page - 1) % pages}"), (f"صفحهٔ {page + 1} از {pages}", "rv:home"),
           ("▶️", f"rv:p:{(page + 1) % pages}")]
    if pages > 1:
        buttons.append(nav)
    if pages > 5:
        buttons.append([("⏮ اول", "rv:p:0"), ("۵ تا عقب", f"rv:p:{max(0, page - 5)}"),
                        ("۵ تا جلو", f"rv:p:{min(pages - 1, page + 5)}"), ("آخر ⏭", f"rv:p:{pages - 1}")])
    if picked:
        buttons.append((f"✅ تأیید {len(picked)} فایل تیک‌خورده", "rv:ok"))
        buttons.append([("📁 تغییر پوشه", "rv:dest:0"), ("🔑 تغییر مجوز", "rv:lic")])
    buttons.append([("☑️ همهٔ صفحه", "rv:sel:1"), ("⬜️ هیچ‌کدام", "rv:sel:0"),
                    ("✔️ حالت تیک" if user["details"] else "🔍 جزئیات", "rv:mode")])
    if pages > 1 and ready:
        buttons.append((f"⚡️ تأیید همهٔ {ready} فایل آماده", "rv:all"))
    return "\n".join(lines), buttons


def publish(conn, actor, ids) -> int:
    count = 0
    for rid in ids:
        rights, status = conn.execute("SELECT rights_status,publish_status FROM resources WHERE id=?",
                                      (rid,)).fetchone()
        if status != "published":
            if rights not in catalog.PUBLIC_RIGHTS:  # «نامشخص» را مدیر خودش گذاشته است
                continue
            catalog.set_publish(conn, actor, rid, "published")
        catalog._update(conn, actor, rid, "recheck", 0)
        count += 1
    return count


def card(conn, rid, actor):
    row = conn.execute("SELECT title,node_id,rights_status FROM resources WHERE id=? AND deleted_at IS NULL",
                       (rid,)).fetchone()
    if not row:
        return home(conn, actor)
    title, node, rights = row
    found = conn.execute("SELECT note FROM enrich WHERE resource_id=?", (rid,)).fetchone()
    text = (f"منبع {rid}: {title}\nپوشه: {_path(conn, node)}\nتشخیص: {found[0] if found else '—'}"
            f"\nمجوز: {ui.RIGHTS[rights]}")
    problem = _problem(conn, rid)
    if problem:
        text += f"\n⚠️ {problem}"
    same = integrity.duplicates(conn, rid)
    if same:
        text += " — محتوای یکسان با: " + "، ".join(map(str, same[:5]))
    return text, [("✅ تأیید و انتشار", f"rv:one:{rid}"),
                  [("✏️ تغییر نام", f"rv:name:{rid}"), ("⛔ رد", f"rv:no:{rid}")],
                  ("🛠 مدیریت کامل", f"m:{rid}"), ("⬅️ بازگشت", "rv:home")]


def _destinations(conn, page):
    nodes = []
    for (node,) in conn.execute("SELECT id FROM nodes WHERE deleted_at IS NULL"):
        path = _path(conn, node)
        if path:
            nodes.append((path, node))
    nodes.sort()
    pages = (len(nodes) - 1) // FOLDERS + 1
    page = max(0, min(page, pages - 1))
    def label(path):  # «قلب» یا «دکتر فائلی ‹ قلب»
        *parents, leaf = path.split(" / ")
        return ui.folder_label(leaf) + (f" ‹ {parents[-1]}" if parents else "")

    buttons = [(label(path), f"rv:mv:{node}") for path, node in nodes[page * FOLDERS:(page + 1) * FOLDERS]]
    if pages > 1:
        buttons.append([("◀️", f"rv:dest:{(page - 1) % pages}"), (f"{page + 1} از {pages}", f"rv:dest:{page}"),
                        ("▶️", f"rv:dest:{(page + 1) % pages}")])
    return "فایل‌های تیک‌خورده به کدام پوشه بروند؟", buttons + [("⬅️ انصراف", "rv:home")]


def action(conn, actor, args):
    """دکمه‌های rv:…؛ بررسی مدیر بودن با فراخواننده است."""
    what, value = args[0], args[1] if len(args) > 1 else ""
    user = _user(actor)
    if what == "home":
        return home(conn, actor)
    if what == "p":
        user["page"] = int(value)
    elif what == "t":
        user["flip"] ^= {int(value)}
    elif what == "mode":
        user["details"] = not user["details"]
    elif what == "sel":
        for rid in user["seen"]:
            ready = not _problem(conn, rid)
            (user["flip"].add if ready != (value == "1") else user["flip"].discard)(rid)
    elif what == "ok":
        count = publish(conn, actor, _picked(conn, user))
        return home(conn, actor, f"✅ {count} فایل تأیید شد.\n")
    elif what == "all":
        ready = [r for r in _queue(conn)[0] if not _problem(conn, r[0])]
        user["all"] = {r[0]: (r[1], r[2]) for r in ready}
        folders = {}
        for r in ready:
            folders[r[3]] = folders.get(r[3], 0) + 1
        listing = "\n".join(f"📁 {path[-60:]}: {n}" for path, n in list(folders.items())[:40])
        return (f"{len(ready)} فایل آماده تأیید و منتشر می‌شوند:\n{listing}",
                [(f"✅ بله، هر {len(ready)} فایل", "rv:yes"), ("⬅️ انصراف", "rv:home")])
    elif what == "yes":
        now = {r[0]: (r[1], r[2]) for r in _queue(conn)[0]}
        count = publish(conn, actor, [i for i, s in user["all"].items() if now.get(i) == s and not _problem(conn, i)])
        user["all"] = {}
        return home(conn, actor, f"✅ {count} فایل تأیید شد.\n")
    elif what == "dest":
        return _destinations(conn, int(value))
    elif what == "mv":
        ids = _picked(conn, user)
        for rid in ids:
            catalog.move_resource(conn, actor, rid, int(value))
            with conn:  # جای انتخابی مدیر دیگر حدس نیست
                conn.execute("UPDATE enrich SET share=100 WHERE resource_id=?", (rid,))
            user["flip"].discard(rid)
        return home(conn, actor, f"📁 {len(ids)} فایل منتقل شد؛ برای انتشار تأیید کنید.\n")
    elif what == "lic":
        return (f"مجوز {len(_picked(conn, user))} فایل تیک‌خورده:",
                [(label, f"rv:set:{key}") for key, label in ui.RIGHTS.items()] + [("⬅️ انصراف", "rv:home")])
    elif what == "set":
        if value not in ui.RIGHTS:
            raise ValueError("مجوز نامعتبر")
        ids = _picked(conn, user)
        for rid in ids:
            catalog.set_rights(conn, actor, rid, value)
        return home(conn, actor, f"🔑 مجوز {len(ids)} فایل عوض شد.\n")
    elif what == "i":
        return card(conn, int(value), actor)
    elif what in ("one", "no"):
        number = int(value)
        if number not in [r[0] for r in _queue(conn)[0]]:
            raise ValueError("این منبع دیگر در صف تأیید نیست")
        if what == "one":
            if not publish(conn, actor, [number]):
                raise ValueError("با مجوز فعلی قابل انتشار نیست")
        else:
            catalog.set_publish(conn, actor, number, "withdrawn")
    return home(conn, actor)
