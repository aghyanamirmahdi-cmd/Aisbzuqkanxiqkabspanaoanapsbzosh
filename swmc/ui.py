"""صفحه‌های ربات به‌صورت (متن، دکمه‌ها)؛ مستقل از کتابخانهٔ تلگرام تا قابل تست باشد."""
from . import catalog, integrity, library, links, meta, premium, search
from .search_norm import norm

PAGE = 20
RIGHTS = {"public_domain": "مالکیت عمومی", "open_license": "مجوز باز", "permission_granted": "اجازهٔ صاحب اثر",
          "user_upload_authorized": "ارسال مجاز کاربر", "licensed_restricted": "مجوز محدود",
          "prohibited": "ممنوع", "unknown": "نامشخص"}


def style(text, data):
    """رنگ دکمه: primary آبی، success سبز، danger قرمز، None همان خاکستری پیش‌فرض تلگرام."""
    kind = data.split(":")[0]
    if data.endswith(":withdrawn") or data.endswith(":prohibited"):
        return "danger"
    if text.startswith(("◀️", "⬅️", "🏠", "بعدی")):
        return None
    if text.startswith(("✅", "⭐ ")) and kind in ("s", "k", "r") or data.endswith(":published"):
        return "success"  # انتخاب فعلی، انتشار، و فایل ویژه
    if kind == "d":
        return "success"
    if kind in ("o", "in", "w", "f") or text.startswith("📁"):
        return "primary"  # پوشه‌ها و جست‌وجو
    return None


ICONS = {"آناتومی": "🦴", "فیزیولوژی": "⚙️", "بیوشیمی": "🧪", "بافت شناسی": "🔬", "جنین شناسی": "👶", "ژنتیک": "🧬",
         "میکروب شناسی": "🦠", "ویروس شناسی": "🦠", "انگل شناسی": "🪱", "قارچ شناسی": "🍄", "ایمنی شناسی": "🛡",
         "پاتولوژی": "🧫", "فارماکولوژی": "💊", "آمار": "📊", "قلب": "🫀", "تنفس": "🫁", "گوارش": "🍽", "کلیه": "💧",
         "غدد": "⚖️", "اعصاب": "🧠", "خون": "🩸", "داخلی": "🩺", "جراحی": "✂️", "کودکان": "🧒", "تولیدمثل": "🤰",
         "روانپزشکی": "💭", "پوست": "✋", "چشم": "👁", "گوش و حلق و بینی": "👂", "رادیولوژی": "🩻",
         "اخلاق پزشکی": "📜", "ورودی": "📥"}
SHORT = 18  # نام بلندتر از این در یک ردیفِ کامل می‌نشیند تا بریده نشود


def folder_label(title) -> str:
    if title.startswith("دکتر "):
        return f"👨‍🏫 {title}"
    if title.startswith("دانشگاه "):
        return f"🎓 {title}"
    return f"{ICONS.get(' '.join(title.replace(chr(0x200c), ' ').split()), '📁')} {title}"


def _group(text, data) -> tuple:
    """(گروه، تعداد در ردیف). گروه None یعنی دکمه تنها می‌ماند."""
    kind, *rest = data.split(":")
    if text.startswith(("◀️", "▶️", "بعدی")):
        return "nav", 3
    if text.startswith(("⬅️", "🏠")):
        return None, 1
    if kind == "f" or (kind == "rv" and rest[:1] == ["mv"]) or kind == "v":
        return "folder", 2
    if kind == "k":
        return "kind", 3
    if kind in ("s", "adm") or (kind == "rv" and rest[:1] == ["set"]):
        return kind, 2
    if kind == "p":
        return "publish", 2
    if kind in ("fav", "inf", "rep"):
        return "file", 2
    if kind in ("g", "c", "mta"):
        return "tools", 2
    return None, 1


def layout(buttons) -> list:
    """دکمه‌های تخت را ردیف‌بندی می‌کند؛ ردیفِ آماده (list) دست نمی‌خورد."""
    rows, open_group = [], None
    for item in buttons:
        if isinstance(item, list):
            rows.append(list(item))
            open_group = None
            continue
        group, width = _group(*item)
        if len(item[0]) > SHORT and group in ("folder", "file", "tools", "adm"):
            group = None
        if group and group == open_group and len(rows[-1]) < width:
            rows[-1].append(item)
        else:
            rows.append([item])
        open_group = group
    return rows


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
    # پوشهٔ خالی نشان داده نمی‌شود تا کاربر به بن‌بست نرسد
    subfolders = [_folder_button(i, t, n) for i, t in folders if (n := _count(conn, i))]
    files = [] if node_id is None else [file_button(conn, i, t) for i, t in catalog.visible_resources(conn, node_id)]
    items = subfolders + files
    buttons = items[page * PAGE:(page + 1) * PAGE]
    key = node_id or 0
    pages = max(1, (len(items) - 1) // PAGE + 1)
    if page > 0:
        buttons.append(("◀️ قبلی", f"f:{key}:{page - 1}"))
    if len(items) > (page + 1) * PAGE:
        buttons.append(("بعدی ▶️", f"f:{key}:{page + 1}"))
    title = "📚 کتابخانهٔ پزشکی\nدرس مورد نظر را انتخاب کنید 👇"
    if node_id is not None:
        names = [conn.execute("SELECT title FROM nodes WHERE id=?", (i,)).fetchone()[0] for i, _ in path][::-1]
        counts = [f"{len(subfolders)} پوشه"] * bool(subfolders) + [f"{len(files)} فایل"] * bool(files)
        title = "📚 " + " › ".join(names) + ("\n" + " • ".join(counts) if counts else "")
        if pages > 1:
            title += f"\nصفحهٔ {page + 1} از {pages}"
        parent = path[1][0] if len(path) > 1 else 0
        buttons.append(("🔎 جست‌وجو در این پوشه", f"o:{node_id}"))
        buttons.append(("⬅️ بازگشت", f"f:{parent}:0"))
    return (title if items else f"{title}\nهنوز فایلی منتشر نشده است."), buttons


def _count(conn, node_id) -> int:
    """تعداد فایل‌های قابل‌مشاهده در پوشه و زیرپوشه‌هایش."""
    children = conn.execute("SELECT id FROM nodes WHERE parent_id=? AND deleted_at IS NULL", (node_id,)).fetchall()
    return len(catalog.visible_resources(conn, node_id)) + sum(_count(conn, r[0]) for r in children)


def _folder_button(node_id, title, count) -> tuple:
    return f"{folder_label(title)} · {count}", f"f:{node_id}:0"


def _matching_folders(conn, query, limit=4) -> list:
    """پوشه‌هایی که نامشان با عبارت می‌خواند؛ کاربر با یک لمس وارد درس می‌شود."""
    wanted = norm(query).strip()
    if len(wanted) < 2:
        return []
    found = []
    for node_id, title in conn.execute("SELECT id,title FROM nodes WHERE deleted_at IS NULL ORDER BY id").fetchall():
        if wanted in norm(title) and (count := _count(conn, node_id)):
            found.append(_folder_button(node_id, title, count))
            if len(found) == limit:
                break
    return found


def results(conn, query, page=0, folder_id=None, kind=None):
    scope = None
    if folder_id is not None:
        try:
            catalog._path(conn, folder_id)
            scope = conn.execute("SELECT title FROM nodes WHERE id=?", (folder_id,)).fetchone()[0]
        except LookupError:
            return "این پوشه در دسترس نیست.", [("🔎 جست‌وجو در کل کتابخانه", "in:0")]
    rows = search.find(conn, query, PAGE + 1, page * PAGE, folder_id, kind)  # یکی اضافه: آیا صفحهٔ بعد هست؟
    folders = _matching_folders(conn, query) if page == 0 and folder_id is None and not kind else []
    buttons = folders + [file_button(conn, i, t) for i, t in rows[:PAGE]]
    if page > 0:
        buttons.append(("◀️ قبلی", f"q:{page - 1}"))
    if len(rows) > PAGE:
        buttons.append(("بعدی ▶️", f"q:{page + 1}"))
    if rows or kind:  # فیلتر فقط وقتی به کار می‌آید
        buttons += [(("✅ " if key == kind else "") + label, f"k:{'' if key == kind else key}")
                    for key, (label, _) in search.KINDS.items()]  # زدن دوباره فیلتر را برمی‌دارد
    if scope is not None:
        buttons.append(("🔎 جست‌وجو در کل کتابخانه", "in:0"))
    if not rows and not folders:
        buttons.append(("📨 درخواست همین منبع", "rq"))
        text = f"برای «{query}» فایلی پیدا نشد.\nواژهٔ کوتاه‌تری بفرستید یا آن را درخواست دهید."
    else:
        text = f"🔎 نتایج «{query}»"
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
