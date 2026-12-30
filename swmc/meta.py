"""متادیتا، سند حقوقی، منشأ و نسخه. پیشنهادها فقط پیشنهادند و با تأیید مدیر ثبت می‌شوند."""
import datetime
import re

from . import catalog
from .search_norm import norm

FIELDS = {"author": "استاد/نویسنده", "university": "دانشگاه", "year": "سال", "language": "زبان",
          "resource_type": "نوع"}
TYPES = ("کتاب", "جزوه", "اسلاید", "نمونه سؤال", "پاسخ‌نامه", "مقاله", "راهنما", "ویدئو", "صوت", "سایر")
_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")


_WORD = r"[ء-يٱ-ۓە\u200c]{2,}"  # حرف فارسی، بدون رقم


def set_field(conn, actor, rid, field, value):
    if field not in FIELDS:
        raise ValueError("فیلد ناشناخته: " + "، ".join(FIELDS))
    value = value.strip()
    if field == "year":
        value = value.translate(_DIGITS)
        if value and not re.fullmatch(r"1[34][0-9]{2}|(19|20)[0-9]{2}", value):
            raise ValueError("سال باید شمسی یا میلادی چهاررقمی باشد")
    if field == "resource_type" and value and norm(value) not in map(norm, TYPES):
        raise ValueError("نوع باید یکی از این‌ها باشد: " + "، ".join(TYPES))
    if len(value) > 100:
        raise ValueError("مقدار بیش از حد بلند است")
    catalog._update(conn, actor, rid, field, value)


def suggest(conn, rid) -> dict:
    """{فیلد: (مقدار، اطمینان، شاهد)} از عنوان و نام فایل؛ فقط فیلدهای خالی."""
    title, name = conn.execute("SELECT title,file_name FROM resources WHERE id=?", (rid,)).fetchone()
    current = dict(zip(FIELDS, conn.execute(f"SELECT {','.join(FIELDS)} FROM resources WHERE id=?", (rid,)).fetchone()))
    text = f"{title} {name}".translate(_DIGITS).replace("_", " ")
    out = {}
    year = re.search(r"(?<![0-9])(1[34][0-9]{2}|20[0-9]{2})(?![0-9])", text)
    if year:
        out["year"] = (year[1], "متوسط", year[0])
    teacher = re.search(rf"(?:استاد|دکتر)\s+({_WORD}(?:\s+{_WORD})?)", title)
    if teacher:
        out["author"] = (teacher[1].strip(), "کم", teacher[0])
    university = re.search(rf"دانشگاه(?:\s+علوم پزشکی)?\s+({_WORD})", title)
    if university:
        out["university"] = (university[1], "متوسط", university[0])
    for kind in TYPES[:-1]:
        if norm(kind) in norm(text):
            out["resource_type"] = (kind, "متوسط", kind)
            break
    persian = len(re.findall(r"[\u0600-\u06FF]", title))
    latin = len(re.findall(r"[A-Za-z]", title))
    if persian + latin >= 6:
        out["language"] = ("فارسی" if persian >= latin else "انگلیسی", "کم", "حروف عنوان")
    return {k: v for k, v in out.items() if not current[k]}


def record_rights(conn, actor, rid, origin, may_distribute=True, expires_on=""):
    origin = origin.strip()
    if not origin or len(origin) > 300:
        raise ValueError("منشأ یا سند مجوز را بنویسید (حداکثر ۳۰۰ نویسه)")
    if expires_on:
        datetime.date.fromisoformat(expires_on)  # تاریخ میلادی YYYY-MM-DD
    with conn:
        row = conn.execute("SELECT uuid FROM resources WHERE id=?", (rid,)).fetchone()
        if row is None:
            raise LookupError("منبع وجود ندارد")
        conn.execute("INSERT INTO rights_records(resource_uuid,origin,may_distribute,expires_on) VALUES(?,?,?,?)",
                     (row[0], origin, int(may_distribute), expires_on))
        catalog._audit(conn, actor, "rights.record", row[0], origin=origin, may_distribute=int(may_distribute),
                       expires_on=expires_on)


def set_version(conn, actor, new_rid, old_rid):
    """new_rid نسخهٔ تازهٔ old_rid است."""
    old = conn.execute("SELECT uuid FROM resources WHERE id=?", (old_rid,)).fetchone()
    new = conn.execute("SELECT uuid FROM resources WHERE id=?", (new_rid,)).fetchone()
    if not old or not new:
        raise LookupError("منبع وجود ندارد")
    seen, current = set(), old[0]
    while current and current not in seen:
        if current == new[0]:
            raise ValueError("زنجیرهٔ نسخه‌ها حلقه می‌شود")
        seen.add(current)
        row = conn.execute("SELECT supersedes_uuid FROM resources WHERE uuid=?", (current,)).fetchone()
        current = row[0] if row else ""
    catalog._update(conn, actor, new_rid, "supersedes_uuid", old[0])


def version_number(conn, rid) -> int:
    number, seen = 1, set()
    row = conn.execute("SELECT supersedes_uuid FROM resources WHERE id=?", (rid,)).fetchone()
    while row and row[0] and row[0] not in seen:
        seen.add(row[0])
        number += 1
        row = conn.execute("SELECT supersedes_uuid FROM resources WHERE uuid=?", (row[0],)).fetchone()
    return number


def newer(conn, rid):
    row = conn.execute("SELECT n.id FROM resources r JOIN resources n ON n.supersedes_uuid=r.uuid "
                       "WHERE r.id=? ORDER BY n.id DESC", (rid,)).fetchone()
    return row[0] if row else None


def origin(conn, rid) -> str:
    """منشأ قابل نمایش؛ آیدی آپلودکننده یا شناسهٔ گروه آرشیو نشان داده نمی‌شود."""
    uid, chat = conn.execute("SELECT uuid,source_chat_id FROM resources WHERE id=?", (rid,)).fetchone()
    row = conn.execute("SELECT origin FROM rights_records WHERE resource_uuid=? ORDER BY id DESC", (uid,)).fetchone()
    if row:
        return row[0]
    return "کانال منبع ثبت‌شده" if chat else "بارگذاری مدیر"


def info(conn, rid) -> str:
    title, size, created, *values = conn.execute(
        f"SELECT title,size_bytes,created_at,{','.join(FIELDS)} FROM resources WHERE id=?", (rid,)).fetchone()
    lines = [title] + [f"{label}: {v}" for label, v in zip(FIELDS.values(), values) if v]
    if size:
        lines.append(f"حجم: {size / 1048576:.1f} مگابایت")
    lines += [f"منشأ: {origin(conn, rid)}", f"نسخه: {version_number(conn, rid)}", f"تاریخ ثبت: {(created or '')[:10]}"]
    return "\n".join(lines)
