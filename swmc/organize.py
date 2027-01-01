"""شناسایی و مرتب‌سازی منابع، و پیش‌نمایش آماده در گروه پشتیبان.

روی همهٔ منابع آرشیوشده اجرا می‌شود (قدیمی و تازه)، یکی‌یکی. قاعده‌ها:
- منبع منتشرشده هم اصلاح می‌شود و برای بازبینی دوباره به /review برمی‌گردد (recheck).
- نام فقط وقتی عوض می‌شود که نام فعلی بی‌معنا باشد (file-12، voice، عدد و …).
- پوشهٔ درسِ ناموجود ساخته می‌شود. جای دستیِ مدیر حفظ می‌شود؛ چیزی خودکار منتشر نمی‌شود.
"""
import asyncio
import io
import json
import logging
import re
import time
import urllib.request

from . import subsystem_manager
from . import catalog, classify, lexicon, pdftext, preview, tags
from .logsafe import redact
from .search_norm import norm

log = logging.getLogger("swmc.organize")
VERSION = 7  # با بالا بردنش همهٔ منابع دوباره بررسی می‌شوند
GAP = 20  # ثانیه بین دو منبع؛ اکانت محدود نشود
TRIES = 3
MARKER = "swmc-preview:"
TEACHER, UNIVERSITY = "دکتر ", "دانشگاه "
# رشته (پوشهٔ اصلی) و دستگاه بدن (زیرپوشه): «فیزیولوژی کلیه» ← فیزیولوژی / کلیه
DISCIPLINES = {"آناتومی", "فیزیولوژی", "بیوشیمی", "بافت شناسی", "جنین شناسی", "پاتولوژی", "فارماکولوژی",
               "داخلی", "جراحی", "کودکان", "رادیولوژی"}
SYSTEMS = {"قلب", "تنفس", "گوارش", "کلیه", "اعصاب", "غدد", "خون", "اندام", "سر و گردن", "تولیدمثل",
           "پوست", "چشم", "گوش و حلق و بینی"}
SECTIONS = ("نمونه سؤال", "گزارش کار")  # زیرپوشهٔ جدا دارند
OTHER = "غیردرسی"
AI_TRIES, AI_WAIT = 8, 6 * 3600  # فایلِ بی‌پاسخ‌مانده دوباره از مدل پرسیده می‌شود
ALERT_AFTER, ALERT_EVERY = 3, 6 * 3600
SUBJECTS = {line.split("|")[0] for line in lexicon.BASE.strip().split("\n")}

_PERSIAN = r"[آ-ی]{2,}"
_NOT_NAME = set("جلسه جزوه دانشگاه درس ترم پارت بخش فصل مبحث ورودی علوم پزشکی گروه نمونه سوال سوالات اسلاید "
                "ویس صوت کلاس خلاصه مقدمه محترم عزیز گرامی سلام امروز میان پایان امتحان قسمت کتاب رفرنس "
                "دانشکده ترمی جدید کامل نهایی تایپی دستنویس فیلم ویدیو".split())
_ORDINALS = dict(zip("اول دوم سوم چهارم پنجم ششم هفتم هشتم نهم دهم".split(), range(1, 11)))
_GENERIC = set("file voice audio document doc photo video scan img image new untitled final copy pdf rec record "
               "فایل ویس صوت جزوه اسلاید جلسه پارت قسمت بخش کلاس درس فیلم ویدیو سند".split())


def teacher(text) -> str:
    """نام استاد پس از «دکتر» یا «استاد»؛ «» اگر مطمئن نباشیم."""
    text = norm(str(text).replace("_", " "))
    for found in re.finditer(rf"(?<![آ-ی])(?:استاد|دکتر)(?:\s+دکتر)?[\s.:]+({_PERSIAN}(?:[ ]{_PERSIAN})?)", text):
        words = []
        for word in found[1].split():
            if word in _NOT_NAME or lexicon.key(word) in lexicon.index():
                break
            words.append(word)
        if words:
            return " ".join(words)
    return ""


def session(text):
    text = norm(str(text).replace("_", " "))
    found = re.search(r"(?:جلسه|پارت|قسمت|session|part)\s*[-#]?\s*(\d{1,2})(?!\d)", text)
    if found:
        return int(found[1])
    found = re.search(r"(?:جلسه|پارت|قسمت)\s+(" + "|".join(_ORDINALS) + r")(?![آ-ی])", text)
    return _ORDINALS[found[1]] if found else None


def generic(title) -> bool:
    """نامی که چیزی از محتوا نمی‌گوید."""
    stem = re.sub(r"\.[A-Za-z0-9]{2,5}$", "", norm(title))
    if re.fullmatch(r"[0-9a-f\-]{12,}", stem):
        return True
    return not [w for w in re.findall(r"[^\W\d_]+", stem.replace("_", " ")) if len(w) > 2 and w not in _GENERIC]


def kind(mime, name, text) -> str:
    name, text = name.lower(), norm(text)
    if re.search(r"نمونه ?س[ؤو]ال", text):
        return "نمونه سؤال"
    if re.search(r"گزارش ?کار", text):
        return "گزارش کار"
    if (mime or "").startswith("audio/"):
        return "صوت"
    if name.endswith((".ppt", ".pptx", ".odp", ".key")) or "اسلاید" in text:
        return "اسلاید"
    return "کتاب" if "کتاب" in text else "جزوه"


def subject(conn, strong, weak):
    """(درس، درصد). strong: عنوان و کپشن؛ weak: متن داخل فایل که شاهد بیشتری می‌خواهد."""
    table = lexicon.index(conn)
    for parts, needed in (([(strong, 3), (weak, 1)], 1), ([(weak, 1)], 3)):
        found = lexicon.chances(parts, table)
        if found:
            best, share = next(iter(found.items()))
            hits = len(set(lexicon.phrases(f"{parts[0][0]}", table)))
            if share >= 50 and hits >= needed:
                return best, share
    return "", 0


def discipline(conn, text) -> str:
    """رشته‌ای که صریح در عنوان یا کپشن آمده؛ «» اگر هیچ یا بیش از یکی."""
    found = lexicon.concepts(text, lexicon.index(conn)) & DISCIPLINES
    return found.pop() if len(found) == 1 else ""


def system(conn, visible, inner) -> str:
    """دستگاه بدن. عنوان و کپشن مقدم است؛ متن فایل فقط با شاهد زیاد و غالب."""
    table = lexicon.index(conn)
    found = lexicon.concepts(visible, table) & SYSTEMS
    if found:
        return found.pop() if len(found) == 1 else ""
    votes = {}
    for phrase in lexicon.phrases(inner, table):
        for name in table.get(lexicon.key(phrase), set()) & SYSTEMS:
            votes[name] = votes.get(name, 0) + 1
    if votes:
        best = max(votes, key=votes.get)
        if votes[best] >= 3 and votes[best] >= 0.6 * sum(votes.values()):
            return best
    return ""


def topic(conn, text, of) -> str:
    """پرتکرارترین عبارت چندواژه‌ای (وگرنه تک‌واژه) از همان درس."""
    table = lexicon.index(conn)
    seen = {}
    for phrase in lexicon.phrases(text, table):
        if lexicon.key(phrase) != lexicon.key(of) and of in lexicon.chances([(phrase, 1)], table):
            seen[phrase] = seen.get(phrase, 0) + 1
    if not seen:
        return ""
    return max(seen, key=lambda p: (" " in p, seen[p], len(p)))


def make_title(conn, rid, parts) -> str:
    label, of, about, number, who = parts
    head = f"{label} {of}" + (f": {about}" if about else "")
    title = " - ".join(x for x in (head, f"جلسه {number}" if number else "", f"دکتر {who}" if who else "") if x)[:190]
    node = conn.execute("SELECT node_id FROM resources WHERE id=?", (rid,)).fetchone()[0]
    used = {r[0] for r in conn.execute("SELECT title FROM resources WHERE node_id=? AND id!=? AND deleted_at IS NULL",
                                       (node, rid))}
    result, n = title, 1
    while result in used:
        n += 1
        result = f"{title} ({n})"
    return result


def is_label(title) -> bool:
    """پوشهٔ استاد یا دانشگاه (نه پوشهٔ درس)."""
    return title.startswith((TEACHER, UNIVERSITY))


def subject_folder(conn, name):
    """کم‌عمق‌ترین پوشهٔ همین درس، اگر وجود داشته باشد."""
    table, found = lexicon.index(conn), []
    for node, title in conn.execute("SELECT id,title FROM nodes WHERE deleted_at IS NULL"):
        if is_label(title):
            continue
        if tags.key(title) == tags.key(name) or lexicon.concepts(title, table) == {name}:
            try:
                found.append((len(catalog._path(conn, node)), tags.key(title) != tags.key(name), node))
            except LookupError:
                continue
    return min(found)[2] if found else None


def _same_folder(table, title, other) -> bool:
    a, b = tags.key(title), tags.key(other)
    if a == b:
        return True
    if title.startswith(TEACHER) or other.startswith(TEACHER):  # «دکتر فائلی» و «دکتر فائلی راد»
        return title.startswith(TEACHER) and other.startswith(TEACHER) and (a.startswith(b) or b.startswith(a))
    return title in SYSTEMS and not is_label(other) and lexicon.concepts(other, table) == {title}


def child(conn, parent, title):
    """زیرپوشه با این نام؛ پوشه‌ای که مدیر حذف کرده دوباره ساخته نمی‌شود (None)."""
    rows = conn.execute("SELECT id,title,deleted_at FROM nodes WHERE parent_id=?", (parent,)).fetchall()
    table = lexicon.index(conn)
    # تطابق دقیق و پوشهٔ موجود مقدم‌اند
    for node, other, deleted in sorted(rows, key=lambda r: (tags.key(r[1]) != tags.key(title), r[2] is not None)):
        if _same_folder(table, title, other):
            return None if deleted else node
    try:
        return catalog.add_folder(conn, 0, title, parent)
    except (ValueError, LookupError):
        return None


def make_subject_folder(conn, name):
    """پوشهٔ درس در ریشه؛ پوشه‌ای که مدیر حذف کرده دوباره ساخته نمی‌شود."""
    table = lexicon.index(conn)
    for (title,) in conn.execute("SELECT title FROM nodes WHERE deleted_at IS NOT NULL"):
        if not is_label(title) and (tags.key(title) == tags.key(name) or lexicon.concepts(title, table) == {name}):
            return None
    return catalog.add_folder(conn, 0, name)


def hand_placed(conn, rid) -> bool:
    """مدیر خودش فایل را آپلود یا جابه‌جا کرده است."""
    uid, bare = conn.execute("SELECT uuid,bare FROM resources WHERE id=?", (rid,)).fetchone()
    if not bare and conn.execute("SELECT 1 FROM audit_logs WHERE target_uuid=? AND action='resource.move' "
                                 "AND actor_id!=0", (uid,)).fetchone():
        return True
    return not conn.execute("SELECT 1 FROM ingestion_jobs WHERE resource_id=? AND idempotency_key LIKE 'doc:%'",
                            (rid,)).fetchone()


def system_first(conn, of, name):
    """اگر مدیر ساختار «دستگاه / رشته» دارد (مثل قلب / فیزیولوژی) همان استفاده می‌شود."""
    root = subject_folder(conn, name)
    if root is None:
        return None
    table = lexicon.index(conn)
    for node, title in conn.execute("SELECT id,title FROM nodes WHERE parent_id=? AND deleted_at IS NULL", (root,)):
        if not is_label(title) and lexicon.concepts(title, table) == {of}:
            return node
    return None


def place(conn, rid, of, who, university, share=100, body="", section=""):
    """پوشهٔ درس / دستگاه / دانشگاه / استاد. حدس ضعیف فقط فایلِ منتشرنشدهٔ پوشهٔ ورودی را جابه‌جا می‌کند."""
    node, hashtags, status = conn.execute("SELECT node_id,tags,publish_status FROM resources WHERE id=?",
                                          (rid,)).fetchone()
    inbox = conn.execute("SELECT 1 FROM sources WHERE folder_id=?", (node,)).fetchone()
    if share < 50 and (status == "published" or not inbox):
        return
    base = tags.folder_for(conn, hashtags, None)
    ruled = base is not None
    body = body if not ruled and of in DISCIPLINES else ""
    if body:
        base = system_first(conn, of, body)
        if base is not None:
            body = ""  # دستگاه همان پوشهٔ بالاتر است
    if base is None and of:
        base = subject_folder(conn, of)
        if base is None and (inbox or not hand_placed(conn, rid)):
            base = make_subject_folder(conn, of)
    if base is None:
        return
    try:
        inside = base in [i for i, _ in catalog._path(conn, node)]
    except LookupError:
        return
    if not (inbox or inside) and (share < 70 or hand_placed(conn, rid)):
        return
    target = base
    # فایلی که مدیر خودش در زیرپوشه‌ای گذاشته عمیق‌تر برده نمی‌شود
    if inside and not inbox and node != base and hand_placed(conn, rid):
        return
    if body and share >= 50:
        target = child(conn, target, body) or target
    if section and share >= 50:
        target = child(conn, target, section) or target
    for title in ((UNIVERSITY + university) if university else "", (TEACHER + who) if who else ""):
        if title:
            target = child(conn, target, title) or target
    # پوشهٔ دقیق‌تری که فایل از قبل در آن است حفظ می‌شود
    if target != node and target not in [i for i, _ in catalog._path(conn, node)]:
        catalog.move_resource(conn, 0, rid, target)


def university_of(conn, chat_id) -> str:
    row = conn.execute("SELECT university FROM sources WHERE chat_id=? AND university!=''", (chat_id,)).fetchone()
    return row[0] if row else ""


def neighbors(conn, rid, chat_id, message_id):
    """(درس، استاد) مشترکِ فایل‌های چسبیده در همان منبع؛ فایل‌های یک مجموعه پشت هم فرستاده می‌شوند."""
    if not chat_id or not message_id:
        return "", ""
    rows = conn.execute(
        "SELECT e.subject,e.teacher FROM resources r JOIN enrich e ON e.resource_id=r.id "
        "WHERE e.share>=50 AND r.source_chat_id=? AND r.id!=? AND ABS(r.source_message_id-?)<=2 AND r.deleted_at IS NULL",
        (chat_id, rid, message_id)).fetchall()
    subjects, teachers = {r[0] for r in rows if r[0]}, {r[1] for r in rows if r[1]}
    return (subjects.pop() if len(subjects) == 1 else "", teachers.pop() if len(teachers) == 1 else "")


def near_system(conn, rid, chat_id, message_id, of) -> str:
    """دستگاه مشترکِ فایل‌های همان مجموعه و همان رشته."""
    if not chat_id or not message_id:
        return ""
    rows = conn.execute(
        "SELECT e.note FROM resources r JOIN enrich e ON e.resource_id=r.id WHERE e.subject=? AND e.share>=50 "
        "AND r.source_chat_id=? AND r.id!=? AND ABS(r.source_message_id-?)<=2 AND r.deleted_at IS NULL",
        (of, chat_id, rid, message_id)).fetchall()
    found = {part for (note,) in rows for part in note.split("، ") if part in SYSTEMS}
    return found.pop() if len(found) == 1 else ""


def admin_set(conn, rid, column) -> bool:
    """آیا مدیر خودش این مشخصه را تغییر داده است."""
    return bool(conn.execute("SELECT 1 FROM audit_logs a JOIN resources r ON r.uuid=a.target_uuid "
                             "WHERE r.id=? AND a.action=? AND a.actor_id!=0", (rid, f"resource.{column}")).fetchone())


def analyze(conn, rid, caption="", head="", now=None, hint=None):
    """مشخصات را تشخیص می‌دهد، در صورت لزوم نام و پوشه را اصلاح می‌کند و نتیجه را ثبت می‌کند."""
    title, name, found, words, mime, status, chat_id, message_id, author, university, rtype = conn.execute(
        "SELECT title,file_name,tags,keywords,mime_type,publish_status,source_chat_id,source_message_id,"
        "author,university,resource_type FROM resources WHERE id=?", (rid,)).fetchone()
    stem = re.sub(r"\.[A-Za-z0-9]{2,5}$", "", name)
    visible = " . ".join(("" if generic(title) else title, stem, caption, found.replace("_", " ")))
    inner = f"{words.replace('_', ' ')} {head[:3000]}"
    who = norm(author) if author else teacher(visible) or teacher(head[:600])
    of, share = subject(conn, visible, inner)
    explicit = discipline(conn, visible)
    if explicit:  # رشتهٔ صریح مهم‌تر از رأی‌گیری واژه‌هاست
        of, share = explicit, max(share if of == explicit else 0, 90)
    near_subject, near_teacher = neighbors(conn, rid, chat_id, message_id)
    if not of and near_subject:
        of, share = near_subject, 50
    if not who and near_teacher and of == near_subject:
        who = near_teacher
    if not of:  # حدس ضعیف؛ در /review با ⚠️ نشان داده می‌شود
        guess = next(iter(lexicon.chances([(visible, 3), (inner, 1)], lexicon.index(conn)).items()), None)
        if guess:
            of, share = guess[0], min(guess[1], 49)
    hint = hint or {}
    other = hint.get("type") == OTHER and not explicit
    used = bool(hint) and (other or bool(hint.get("subject")) and hint["subject"] != explicit and not explicit)
    if other:  # غیردرسی: برای بازبینی علامت می‌خورد
        of, share = OTHER, 40
    elif used:  # برداشت مدل مقدم است؛ فقط رشتهٔ صریحِ عنوان بر آن غلبه دارد
        of, share = hint["subject"], 80
    number = session(visible)
    body = ""
    if of in DISCIPLINES:
        body = (hint.get("system", "") if hint.get("subject") == of else "") or system(conn, visible, inner) \
            or near_system(conn, rid, chat_id, message_id, of)
    university = university or university_of(conn, chat_id)
    label = kind(mime, name, visible)
    if hint.get("type") and label != "صوت":
        label = hint["type"]
    if label != rtype and rtype and hint.get("type") and not admin_set(conn, rid, "resource_type"):
        catalog._update(conn, 0, rid, "resource_type", label)
    for column, old, new in (("author", author, who), ("university", "", university), ("resource_type", rtype, label)):
        current = conn.execute(f"SELECT {column} FROM resources WHERE id=?", (rid,)).fetchone()[0]
        if new and not current:
            catalog._update(conn, 0, rid, column, new)
    if status != "withdrawn":
        before = conn.execute("SELECT title,node_id FROM resources WHERE id=?", (rid,)).fetchone()
        place(conn, rid, of, who, university, share, body, label if label in SECTIONS else "")
        # نام معنادار فقط وقتی عوض می‌شود که مدل آن را گویا نداند و مدیر آن را نگذاشته باشد
        unclear = bool(hint.get("topic")) and not hint.get("title_ok", True) and label != "کتاب" \
            and not hand_placed(conn, rid) and not admin_set(conn, rid, "title")
        if share >= 50 and (generic(title) or unclear):
            about = (hint.get("topic") if hint.get("subject") in ("", of) else "") or topic(conn, f"{caption} . {head[:3000]} . {words.replace('_', ' ')}", of)
            catalog._update(conn, 0, rid, "title", make_title(conn, rid, (label, of, about, number, who)))
        if status == "published" and before != conn.execute(
                "SELECT title,node_id FROM resources WHERE id=?", (rid,)).fetchone():
            catalog._update(conn, 0, rid, "recheck", 1)
    note = "، ".join(x for x in (f"{of} {share:.0f}٪" if of else "درس نامشخص", body, who and f"دکتر {who}",
                                 university, number and f"جلسه {number}",
                                 hint and "هوش مصنوعی") if x)
    with conn:
        conn.execute("INSERT OR REPLACE INTO enrich VALUES(?,?,'done',0,0,?,?,?,?,?,?)",
                     (rid, VERSION, of, share, who, number, note, time.time() if now is None else now))
    return note


def next_resource(conn, now):
    row = conn.execute(
        "SELECT r.id FROM resources r JOIN ingestion_jobs j ON j.resource_id=r.id AND j.state='VERIFIED' "
        "LEFT JOIN enrich e ON e.resource_id=r.id WHERE r.deleted_at IS NULL AND (e.resource_id IS NULL "
        "OR e.version<? OR (e.status='retry' AND e.next_at<=?)) ORDER BY r.id LIMIT 1", (VERSION, now)).fetchone()
    return row[0] if row else None


async def _existing_preview(client, chat, marker):
    async for message in client.iter_messages(chat, limit=20, search=marker):
        if (message.message or "").startswith(marker):
            group = getattr(message, "grouped_id", None)
            if not group:
                return [message.id]
            near = await client.get_messages(chat, ids=list(range(max(1, message.id - 9), message.id + 10)))
            return sorted(m.id for m in near if m and getattr(m, "grouped_id", None) == group)
    return []


async def store_preview(conn, client, rid, backup_chat, data):
    """عکس‌های صفحه‌های اول را در گروه پشتیبان با نشانهٔ قابل‌شناسایی نگه می‌دارد."""
    uid = conn.execute("SELECT uuid FROM resources WHERE id=?", (rid,)).fetchone()[0]
    marker = f"{MARKER}{uid}:"
    images, total = await asyncio.to_thread(preview.render, data)
    if not images:
        return
    ids = await _existing_preview(client, backup_chat, marker)
    if len(ids) != len(images):
        files = []
        for number, image in enumerate(images, 1):
            file = io.BytesIO(image)
            file.name = f"preview{number}.jpg"
            files.append(file)
        sent = await client.send_file(backup_chat, files, caption=[f"{marker}{total}"] + [""] * (len(files) - 1))
        ids = [m.id for m in (sent if isinstance(sent, list) else [sent])]
    with conn:
        conn.execute("INSERT OR REPLACE INTO preview_archive VALUES(?,?,?,?)",
                     (rid, backup_chat, total, json.dumps(ids)))


def stored_preview(conn, rid):
    """(گروه، تعداد کل صفحه‌ها، آیدی پیام‌ها) یا None."""
    row = conn.execute("SELECT chat_id,total,message_ids FROM preview_archive WHERE resource_id=?", (rid,)).fetchone()
    return (row[0], row[1], json.loads(row[2])) if row else None


def _head(data) -> str:
    try:
        return pdftext.head(data)
    except Exception:
        return ""


def _send(token, chat_id, text):
    request = urllib.request.Request(f"https://api.telegram.org/bot{token}/sendMessage",
                                     json.dumps({"chat_id": chat_id, "text": text}).encode(),
                                     {"content-type": "application/json"})
    urllib.request.urlopen(request, timeout=20).close()


def notifier(token, admin_ids):
    """پیام از طرف ربات به مدیرهای اصلی."""
    def notify(text):
        for admin in admin_ids:
            try:
                _send(token, admin, text)
            except Exception as error:
                log.warning("notify: %s", redact(error))
    return notify


def ai_health(conn, notify, problem="", now=None):
    """پس از چند خطای پشت‌سرهم خبر می‌دهد (حداکثر هر ۶ ساعت)؛ وصل‌شدن دوباره هم اعلام می‌شود."""
    now = time.time() if now is None else now
    row = conn.execute("SELECT value FROM settings WHERE key='ai_health'").fetchone()
    fails, told = json.loads(row[0]) if row else (0, 0)
    text = ""
    if problem:
        fails += 1
        if fails >= ALERT_AFTER and now - told >= ALERT_EVERY:
            told = now
            text = (f"⚠️ هوش مصنوعی کار نمی‌کند: {problem}\nفعلاً دسته‌بندی با قاعده‌های خود ربات انجام می‌شود.\n"
                    "/aitest برای آزمایش، /aimodel برای عوض‌کردن مدل؛ برای سرویس دیگر GAPGPT_API_KEY و "
                    "AI_BASE_URL را عوض کنید.")
    else:
        if told:
            text = "✅ هوش مصنوعی دوباره کار می‌کند."
        fails, told = 0, 0
    with conn:
        conn.execute("INSERT OR REPLACE INTO settings VALUES('ai_health',?)", (json.dumps([fails, told]),))
    if text and notify:
        notify(text)


async def _report(conn, notify, problem):
    texts = []
    ai_health(conn, texts.append, problem)
    for text in texts:
        if notify:
            await asyncio.to_thread(notify, text)


async def ask_ai(conn, rid, caption, head, ai, notify=None):
    """(برداشت مدل، آیا خطا داد). خطای سرویس مرتب‌سازی را متوقف نمی‌کند."""
    if not ai:
        return None, False
    title, name, status = conn.execute("SELECT title,file_name,publish_status FROM resources WHERE id=?",
                                       (rid,)).fetchone()
    if not classify.reads_content(conn):
        head = ""
    stem = re.sub(r"\.[A-Za-z0-9]{2,5}$", "", name)
    if status == "withdrawn" or (generic(title) and generic(stem) and not caption.strip() and not head.strip()):
        return None, False
    key, model, url = ai
    try:
        hint = await asyncio.to_thread(classify.ai_analyze, key, classify.current_model(conn, model), title, name,
                                       caption, SUBJECTS, SYSTEMS, head, url=url)
    except Exception as error:
        log.warning("ai %s: %s", rid, redact(error))
        await _report(conn, notify, classify.failure(error))
        return None, True
    await _report(conn, notify, "")
    return hint, False


async def process(conn, client, rid, backup_chat, ai=None, notify=None):
    tried = conn.execute("SELECT tries FROM enrich WHERE resource_id=?", (rid,)).fetchone()
    tried = tried[0] if tried else 0
    try:
        name, mime, size, chat_id, message_id, words = conn.execute(
            "SELECT file_name,mime_type,size_bytes,source_chat_id,source_message_id,keywords "
            "FROM resources WHERE id=?", (rid,)).fetchone()
        caption = head = ""
        if chat_id and message_id:
            try:  # کپشن اصلی در کانال منبع است؛ نبودنش مهم نیست
                source = await client.get_messages(chat_id, ids=message_id)
                caption = (source.message or "") if source else ""
            except Exception as error:
                if type(error).__name__ == "FloodWaitError":
                    raise
        is_pdf = mime == "application/pdf" or name.lower().endswith(".pdf")
        if is_pdf and (size or 0) <= pdftext.MAX_BYTES:
            chat, message = conn.execute("SELECT chat_id,message_id FROM archive_objects "
                                         "WHERE resource_id=? AND role='primary'", (rid,)).fetchone()
            data = await client.download_media(await client.get_messages(chat, ids=message), file=bytes)
            head = await asyncio.to_thread(_head, data)
            try:
                if not words:
                    found = await asyncio.to_thread(pdftext.keywords, data)
                    if found:
                        catalog._update(conn, 0, rid, "keywords", found)
                if not stored_preview(conn, rid):
                    await store_preview(conn, client, rid, backup_chat, data)
            except Exception as error:  # PDF خراب یا رمزدار: نام و پوشه همچنان بررسی می‌شود
                if type(error).__name__ == "FloodWaitError":
                    raise
                log.warning("preview %s: %s", rid, redact(error))
        hint, broken = await ask_ai(conn, rid, caption, head, ai, notify)
        analyze(conn, rid, caption, head, hint=hint)
        if broken and tried + 1 < AI_TRIES:  # بعداً دوباره از مدل پرسیده می‌شود
            with conn:
                conn.execute("UPDATE enrich SET status='retry',tries=?,next_at=? WHERE resource_id=?",
                             (tried + 1, time.time() + AI_WAIT, rid))
    except Exception as error:
        if type(error).__name__ == "FloodWaitError":
            raise
        log.warning("organize %s: %s", rid, redact(error))
        status = "retry" if tried + 1 < TRIES else "failed"
        with conn:
            conn.execute("INSERT OR REPLACE INTO enrich VALUES(?,?,?,?,?,'',0,'',NULL,?,?)",
                         (rid, VERSION, status, tried + 1, time.time() + 600,
                          redact(f"{type(error).__name__}: {error}")[:200], time.time()))


async def run_forever(conn, client, backup_chat, sleep=asyncio.sleep, ai=None, notify=None):
    while True:
        wait = GAP
        try:
            rid = next_resource(conn, time.time()) if subsystem_manager.enabled(conn, "library") else None
            if rid is not None:
                await process(conn, client, rid, backup_chat, ai, notify)
        except Exception as error:  # FloodWait
            wait = max(GAP, getattr(error, "seconds", 0) + 1)
            log.warning("organize: %s", redact(error))
        await sleep(wait)


def set_university(conn, actor, source_id, name):
    """دانشگاه منبع؛ فایل‌های همین منبع دوباره بررسی می‌شوند."""
    name = " ".join(norm(name).removeprefix("دانشگاه ").split())
    if not name or len(name) > 60:
        raise ValueError("نام دانشگاه خالی یا بیش از حد بلند است")
    with conn:
        row = conn.execute("SELECT chat_id,university FROM sources WHERE id=?", (source_id,)).fetchone()
        if row is None:
            raise LookupError("منبع پیدا نشد")
        conn.execute("UPDATE sources SET university=? WHERE id=?", (name, source_id))
        catalog._audit(conn, actor, "source.university", str(source_id), value=name)
        if row[0]:
            conn.execute("UPDATE resources SET university=? WHERE source_chat_id=? AND university IN ('',?)",
                         (name, row[0], row[1]))
            conn.execute("DELETE FROM enrich WHERE resource_id IN (SELECT id FROM resources WHERE source_chat_id=?)",
                         (row[0],))
    return name
