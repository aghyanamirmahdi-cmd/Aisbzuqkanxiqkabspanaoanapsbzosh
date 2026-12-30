"""صفحه‌های ربات به‌صورت (متن، دکمه‌ها)؛ مستقل از کتابخانهٔ تلگرام تا قابل تست باشد."""
from . import catalog, integrity, library, links, meta, premium, search

PAGE = 20
RIGHTS = {"public_domain": "مالکیت عمومی", "open_license": "مجوز باز", "permission_granted": "اجازهٔ صاحب اثر",
          "user_upload_authorized": "ارسال مجاز کاربر", "licensed_restricted": "مجوز محدود",
          "prohibited": "ممنوع", "unknown": "نامشخص"}


def style(text, data):
    """رنگ دکمه: primary آبی، success سبز، danger قرمز، None همان خاکستری پیش‌فرض تلگرام."""
    kind = data.split(":")[0]
    if data.endswith(":withdrawn") or data.endswith(":prohibited"):
        return "danger"
    if text.startswith(("✅", "⭐ ")) and kind in ("s", "k", "r") or data.endswith(":published"):
        return "success"  # انتخاب فعلی، انتشار، و فایل ویژه
    if kind == "d":
        return "success"
    if kind in ("o", "in", "w") or text.startswith("📁"):
        return "primary"  # پوشه‌ها و جست‌وجو
    return None


def file_button(conn, rid, title):
    premium_file = conn.execute("SELECT premium FROM resources WHERE id=?", (rid,)).fetchone()[0]
    return f"{'⭐' if premium_file else '📄'} {title}", f"r:{rid}"


def folder(conn, node_id=None, page=0):
    if node_id is not None:
        try:
            path = catalog._path(conn, node_id)
        except LookupError:
            return "این پوشه در دسترس نیست.", [("🏠 خانه", "f:0:0")]
    folders = conn.execute("SELECT id,title FROM nodes WHERE parent_id IS ? AND deleted_at IS NULL ORDER BY id",
                           (node_id,)).fetchall()
    items = [(f"📁 {t}", f"f:{i}:0") for i, t in folders]
    if node_id is not None:
        items += [file_button(conn, i, t) for i, t in catalog.visible_resources(conn, node_id)]
    buttons = items[page * PAGE:(page + 1) * PAGE]
    key = node_id or 0
    if page > 0:
        buttons.append(("◀️ قبلی", f"f:{key}:{page - 1}"))
    if len(items) > (page + 1) * PAGE:
        buttons.append(("بعدی ▶️", f"f:{key}:{page + 1}"))
    title = "📚 کتابخانه"
    if node_id is not None:
        title = conn.execute("SELECT title FROM nodes WHERE id=?", (node_id,)).fetchone()[0]
        parent = path[1][0] if len(path) > 1 else 0
        buttons.append(("🔎 جست‌وجو در این پوشه", f"o:{node_id}"))
        buttons.append(("⬅️ بازگشت", f"f:{parent}:0"))
    return (title if items else f"{title}\nهنوز چیزی اینجا نیست."), buttons


def results(conn, query, page=0, folder_id=None, kind=None):
    scope = None
    if folder_id is not None:
        try:
            catalog._path(conn, folder_id)
            scope = conn.execute("SELECT title FROM nodes WHERE id=?", (folder_id,)).fetchone()[0]
        except LookupError:
            return "این پوشه در دسترس نیست.", [("🔎 جست‌وجو در کل کتابخانه", "in:0")]
    rows = search.find(conn, query, PAGE + 1, page * PAGE, folder_id, kind)  # یکی اضافه: آیا صفحهٔ بعد هست؟
    buttons = [file_button(conn, i, t) for i, t in rows[:PAGE]]
    if page > 0:
        buttons.append(("◀️ قبلی", f"q:{page - 1}"))
    if len(rows) > PAGE:
        buttons.append(("بعدی ▶️", f"q:{page + 1}"))
    buttons += [(("✅ " if key == kind else "") + label, f"k:{'' if key == kind else key}")
                for key, (label, _) in search.KINDS.items()]  # زدن دوباره فیلتر را برمی‌دارد
    if scope is not None:
        buttons.append(("🔎 جست‌وجو در کل کتابخانه", "in:0"))
    text = "نتایج:" if rows else "چیزی پیدا نشد."
    return (f"{text}\nپوشه: {scope}" if scope else text), buttons


def copies(conn, rid):
    """پیام‌های قابل تحویل (اصلی سپس پشتیبان)، فقط اگر منبع برای عموم دیده می‌شود."""
    row = conn.execute("SELECT node_id,title,bare FROM resources WHERE id=?", (rid,)).fetchone()
    if not row or rid not in [r[0] for r in catalog.visible_resources(conn, row[0])]:
        return None, []
    found = conn.execute("SELECT chat_id,message_id FROM archive_objects WHERE resource_id=? "
                         "AND status!='damaged' ORDER BY role DESC", (rid,)).fetchall()  # primary قبل از backup
    return "" if row[2] else links.clean(row[1]), found  # bare: بدون کپشن


def locked(conn, rid, user_id) -> bool:
    row = conn.execute("SELECT premium FROM resources WHERE id=?", (rid,)).fetchone()
    return bool(row and row[0]) and not premium.active(conn, user_id)


def deliver(conn, rid, copy, user_id=None, admin=False, free_limit=0) -> bool:
    if not admin and (locked(conn, rid, user_id) or library.quota_left(conn, user_id, free_limit) == 0):
        return False
    title, found = copies(conn, rid)
    for chat_id, message_id in found:
        try:
            copy(chat_id, message_id, title)  # عنوان جای کپشن داخلی آرشیو می‌نشیند
        except Exception:
            continue
        if user_id is not None:
            library.record(conn, user_id, rid)
        return True
    return False


def manage(conn, rid):
    row = conn.execute("SELECT title,rights_status,publish_status FROM resources WHERE id=? AND deleted_at IS NULL",
                       (rid,)).fetchone()
    if not row:
        return "منبع پیدا نشد.", []
    job = conn.execute("SELECT state FROM ingestion_jobs WHERE resource_id=?", (rid,)).fetchone()
    text = f"منبع {rid}: {row[0]}\nمجوز: {RIGHTS[row[1]]}\nانتشار: {row[2]}\nآرشیو: {job[0] if job else '—'}"
    found = conn.execute("SELECT tags FROM resources WHERE id=?", (rid,)).fetchone()[0]
    if found:
        text += "\nهشتگ‌ها: " + " ".join(f"#{t}" for t in found.split())
    words = conn.execute("SELECT keywords FROM resources WHERE id=?", (rid,)).fetchone()[0]
    if words:
        text += "\nکلیدواژه‌های متن: " + "، ".join(words.split()[:10])
    text += f"\nمنشأ: {meta.origin(conn, rid)}\nنسخه: {meta.version_number(conn, rid)}"
    same = integrity.duplicates(conn, rid)
    if same:
        text += "\n⚠️ محتوای یکسان با منبع: " + "، ".join(map(str, same[:5]))
    buttons = [(("✅ " if key == row[1] else "") + label, f"s:{rid}:{key}") for key, label in RIGHTS.items()]
    buttons += [("📢 انتشار", f"p:{rid}:published"), ("⛔ پس گرفتن", f"p:{rid}:withdrawn")]
    is_premium = conn.execute("SELECT premium FROM resources WHERE id=?", (rid,)).fetchone()[0]
    buttons.append(("⭐ ویژه است (رایگان شود)" if is_premium else "⭐ ویژه شود", f"g:{rid}:{1 - is_premium}"))
    buttons.append(("🧠 پیشنهاد دسته", f"c:{rid}"))
    buttons.append(("🏷 پیشنهاد مشخصات", f"mta:{rid}"))
    return text, buttons


def pending(conn):
    rows = conn.execute("SELECT id,title FROM resources WHERE deleted_at IS NULL AND publish_status!='published' "
                        "ORDER BY id DESC LIMIT 30").fetchall()
    return ("منابع منتشرنشده:" if rows else "موردی نیست."), [(f"{i} | {t[:40]}", f"m:{i}") for i, t in rows]


def admin_action(conn, actor, data):
    """m:<id> | s:<id>:<rights> | p:<id>:<status>. بررسی ادمین بودن با فراخواننده است."""
    kind, rid, *value = data.split(":")
    rid = int(rid)
    try:
        if kind == "s" and value[0] in RIGHTS:
            catalog.set_rights(conn, actor, rid, value[0])
        elif kind == "p" and value[0] in ("published", "withdrawn"):
            if value[0] == "published" and not conn.execute(
                    "SELECT 1 FROM ingestion_jobs WHERE resource_id=? AND state='VERIFIED'", (rid,)).fetchone():
                raise ValueError("هنوز در هر دو آرشیو تأیید نشده است.")
            catalog.set_publish(conn, actor, rid, value[0])
        elif kind == "g" and value[0] in ("0", "1"):
            catalog.set_premium(conn, actor, rid, value[0] == "1")
    except (LookupError, ValueError) as error:
        text, buttons = manage(conn, rid)
        return f"⚠️ {error}\n\n{text}", buttons
    return manage(conn, rid)
