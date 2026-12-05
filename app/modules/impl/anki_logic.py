"""منطق خالص ماژول «کارت‌های حافظه» (شبیه Anki): زمان‌بندی مرور و تجزیهٔ فایل‌های ورودی.
هیچ وابستگی به FastAPI/SQLAlchemy ندارد تا جداگانه تست شود. فقط کتابخانهٔ استاندارد پایتون."""
import csv
import html
import io
import json
import re
import sqlite3
import tempfile
import zipfile
from datetime import datetime, timedelta

# ───────────── زمان‌بندی (الگوریتم SM-2 با گام‌های یادگیری، مانند Anki) ─────────────
NEW, LEARN, REVIEW, RELEARN = 0, 1, 2, 3
LEARN_STEPS = (1, 10)       # دقیقه
RELEARN_STEPS = (10,)       # دقیقه
START_EASE, MIN_EASE, MAX_IVL = 2500, 1300, 36500
AGAIN, HARD, GOOD, EASY = 1, 2, 3, 4


def schedule(c: dict, rating: int, now: datetime) -> dict:
    """c: state, step, ivl(روز), ease(هزارم), reps, lapses → دیکشنری جدید با due_at؛ ورودی را تغییر نمی‌دهد."""
    if rating not in (AGAIN, HARD, GOOD, EASY):
        raise ValueError("rating")
    c = dict(c)
    st, step, ivl, ease = c["state"], c.get("step", 0), c.get("ivl", 0), c.get("ease", START_EASE)
    c["reps"] = c.get("reps", 0) + 1

    def graduate(days, new_state=REVIEW):
        c.update(state=new_state, step=0, ivl=max(1, min(days, MAX_IVL)))
        c["due_at"] = now + timedelta(days=c["ivl"])

    def stepping(steps, idx, state):
        c.update(state=state, step=idx)
        c["due_at"] = now + timedelta(minutes=steps[idx])

    if st in (NEW, LEARN, RELEARN):
        steps = RELEARN_STEPS if st == RELEARN else LEARN_STEPS
        step = min(step, len(steps) - 1) if st != NEW else 0
        state = RELEARN if st == RELEARN else LEARN
        if rating == AGAIN:
            stepping(steps, 0, state)
        elif rating == HARD:
            stepping(steps, step, state)
        elif rating == GOOD:
            if step + 1 >= len(steps):
                graduate(max(1, ivl) if st == RELEARN else 1)
            else:
                stepping(steps, step + 1, state)
        else:  # EASY
            graduate(max(1, ivl) + 1 if st == RELEARN else 4)
    else:  # REVIEW
        if rating == AGAIN:
            c["lapses"] = c.get("lapses", 0) + 1
            c["ease"] = max(MIN_EASE, ease - 200)
            c["ivl"] = max(1, int(ivl * 0.2))
            stepping(RELEARN_STEPS, 0, RELEARN)
        elif rating == HARD:
            c["ease"] = max(MIN_EASE, ease - 150)
            graduate(max(ivl + 1, round(ivl * 1.2)))
        elif rating == GOOD:
            graduate(max(ivl + 1, round(ivl * ease / 1000)))
        else:
            c["ease"] = ease + 150
            graduate(max(ivl + 1, round(ivl * ease / 1000 * 1.3)))
    return c


def preview(c: dict, now: datetime) -> list[int]:
    """فاصلهٔ بعدی (ثانیه) برای چهار دکمهٔ مرور، تا روی دکمه‌ها نمایش داده شود."""
    return [int((schedule(c, r, now)["due_at"] - now).total_seconds()) for r in (AGAIN, HARD, GOOD, EASY)]


def day_start_utc(now: datetime, tz_min: int) -> datetime:
    """آغاز روز محلی کاربر (tz_min = مقدار getTimezoneOffset مرورگر، تهران = ‎-210‏) به‌صورت UTC بدون tzinfo."""
    tz_min = max(-840, min(840, tz_min))
    local = now - timedelta(minutes=tz_min)
    return local.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(minutes=tz_min)


# ───────────── تجزیهٔ فایل‌های ورودی ─────────────
MAX_CARDS = 20000
MAX_FIELD = 4000
CLOZE_RE = re.compile(r"\{\{c(\d+)::(.*?)(?:::(.*?))?\}\}", re.S)


class ImportError_(ValueError):
    pass


def clean_html(s: str) -> tuple[str, int]:
    """HTML کارت‌های Anki → متن ساده. تعداد رسانه‌های حذف‌شده (تصویر/صوت) را هم برمی‌گرداند."""
    media = len(re.findall(r"<img\b|\[sound:[^\]]*\]", s, flags=re.I))
    s = re.sub(r"\[sound:[^\]]*\]", "", s)
    s = re.sub(r"<img\b[^>]*>", "", s, flags=re.I)
    s = re.sub(r"<br\s*/?>|</(div|p|li|tr)>", "\n", s, flags=re.I)
    s = re.sub(r"<[^>]+>", "", s)
    s = html.unescape(s).replace("\xa0", " ")
    s = re.sub(r"\n{3,}", "\n\n", s).strip()
    return s[:MAX_FIELD], media


def cloze_numbers(text: str) -> list[int]:
    return sorted({int(m.group(1)) for m in CLOZE_RE.finditer(text)})


def _card(deck, front, back, tags="", kind="basic", cloze_idx=0):
    return dict(deck=deck, front=front, back=back, tags=tags[:200], kind=kind, cloze_idx=cloze_idx)


def _expand(deck, front, back, tags):
    """یک یادداشت متنی → کارت(ها). متن دارای {{c1::…}} کارت cloze به‌ازای هر شماره می‌سازد."""
    nums = cloze_numbers(front)
    if nums:
        return [_card(deck, front, back, tags, "cloze", n) for n in nums]
    return [_card(deck, front, back, tags)]


def decode_text(raw: bytes) -> str:
    for enc in ("utf-8-sig", "utf-16"):
        try:
            return raw.decode(enc)
        except UnicodeError:
            pass
    return raw.decode("cp1256", errors="replace")


def parse_text(raw: bytes, deck: str) -> tuple[list[dict], int]:
    """txt/csv/tsv: ستون ۱ روی کارت، ستون ۲ پشت کارت، ستون ۳ (اختیاری) برچسب‌ها. خروجی Anki (#separator…) هم پشتیبانی می‌شود."""
    text = decode_text(raw)
    sep, is_html, lines = None, False, []
    names = {"tab": "\t", "comma": ",", "semicolon": ";", "pipe": "|", "space": " "}
    for ln in text.splitlines():
        if ln.startswith("#"):
            m = re.match(r"#separator:(.+)", ln)
            if m:
                v = m.group(1).strip()
                sep = names.get(v.lower(), v[:1] if len(v) == 1 else None)
            if ln.lower().startswith("#html:true"):
                is_html = True
            continue
        if ln.strip():
            lines.append(ln)
    if not lines:
        raise ImportError_("فایل خالی است")
    if sep is None:
        sample = "\n".join(lines[:20])
        counts = {d: sample.count(d) for d in ("\t", ";", ",")}
        sep = max(counts, key=counts.get) if max(counts.values()) else "\t"
    rows = list(csv.reader(io.StringIO("\n".join(lines)), delimiter=sep))
    if rows and [x.strip().lower() for x in rows[0][:2]] in (["front", "back"], ["روی کارت", "پشت کارت"], ["سوال", "جواب"], ["question", "answer"]):
        rows = rows[1:]
    out, media = [], 0
    for r in rows:
        if len(r) < 2:
            continue
        f, b = r[0], r[1]
        if is_html or "<" in f or "<" in b:
            (f, m1), (b, m2) = clean_html(f), clean_html(b)
            media += m1 + m2
        f, b = f.strip()[:MAX_FIELD], b.strip()[:MAX_FIELD]
        if f and (b or CLOZE_RE.search(f)):
            out += _expand(deck, f, b, (r[2] if len(r) > 2 else "").strip())
        if len(out) > MAX_CARDS:
            raise ImportError_(f"حداکثر {MAX_CARDS} کارت در هر بار ورود مجاز است")
    if not out:
        raise ImportError_("هیچ کارتی پیدا نشد. هر خط باید «روی کارت» و «پشت کارت» داشته باشد (جداشده با Tab، ویرگول یا ;)")
    return out, media


def parse_json(raw: bytes, deck: str) -> tuple[list[dict], int]:
    try:
        d = json.loads(decode_text(raw))
    except ValueError:
        raise ImportError_("فایل JSON معتبر نیست")
    items = d.get("cards") if isinstance(d, dict) else d
    if not isinstance(items, list):
        raise ImportError_("ساختار JSON باید فهرستی از کارت‌ها باشد")
    out = []
    for it in items:
        if not isinstance(it, dict):
            continue
        f, b = str(it.get("front", "")).strip()[:MAX_FIELD], str(it.get("back", "")).strip()[:MAX_FIELD]
        tags = it.get("tags", "")
        tags = " ".join(tags) if isinstance(tags, list) else str(tags)
        dk = str(it.get("deck") or deck)[:80]
        if f and (b or CLOZE_RE.search(f)):
            out += _expand(dk, f, b, tags.strip())
    if not out:
        raise ImportError_("هیچ کارتی پیدا نشد")
    if len(out) > MAX_CARDS:
        raise ImportError_(f"حداکثر {MAX_CARDS} کارت در هر بار ورود مجاز است")
    return out, 0


MAX_APKG_UNPACKED = 120 * 1024 * 1024


def parse_apkg(raw: bytes, deck: str) -> tuple[list[dict], int]:
    """بستهٔ Anki (.apkg): فقط متن یادداشت‌ها و برچسب‌ها. زمان‌بندی/پیشرفت قبلی و رسانه‌ها وارد نمی‌شوند."""
    try:
        z = zipfile.ZipFile(io.BytesIO(raw))
    except zipfile.BadZipFile:
        raise ImportError_("فایل apkg معتبر نیست")
    names = set(z.namelist())
    db_name = next((n for n in ("collection.anki21", "collection.anki2") if n in names), None)
    if not db_name:
        if "collection.anki21b" in names:
            raise ImportError_("این بسته با فرمت جدید Anki ساخته شده. هنگام خروجی گرفتن گزینهٔ «Support older Anki versions» را فعال کنید، یا خروجی «Notes in Plain Text» بگیرید.")
        raise ImportError_("پایگاه‌داده‌ای داخل فایل apkg پیدا نشد")
    info = z.getinfo(db_name)
    if info.file_size > MAX_APKG_UNPACKED:
        raise ImportError_("حجم بستهٔ باز‌شده زیاد است")
    with tempfile.NamedTemporaryFile(suffix=".db") as tf:
        with z.open(db_name) as src:
            data = src.read(MAX_APKG_UNPACKED + 1)
        if len(data) > MAX_APKG_UNPACKED:
            raise ImportError_("حجم بستهٔ باز‌شده زیاد است")
        tf.write(data); tf.flush()
        try:
            con = sqlite3.connect(f"file:{tf.name}?mode=ro", uri=True)
            col = con.execute("select models, decks from col").fetchone()
            models, decks = json.loads(col[0]), json.loads(col[1])
            notes = {r[0]: r for r in con.execute("select id, mid, flds, tags from notes")}
            cards = con.execute("select nid, did, ord from cards order by nid, ord").fetchall()
            con.close()
        except (sqlite3.Error, ValueError, TypeError, IndexError):
            raise ImportError_("ساختار پایگاه‌دادهٔ Anki قابل خواندن نیست")
    out, media, seen = [], 0, set()
    for nid, did, ord_ in cards:
        n = notes.get(nid)
        if not n or (nid, ord_) in seen:
            continue
        seen.add((nid, ord_))
        model = models.get(str(n[1]), {})
        fields = n[2].split("\x1f")
        cleaned = []
        for f in fields:
            t, m = clean_html(f) if "<" in f or "[sound" in f or "&" in f else (f.strip()[:MAX_FIELD], 0)
            cleaned.append(t); media += m
        dname = (decks.get(str(did), {}).get("name") or deck).replace("::", " / ")[:80]
        if dname.lower() == "default" and len(decks) > 1:
            dname = deck
        tags = n[3].strip()
        if model.get("type") == 1:  # cloze
            # متن خام (با {{c1::}}) لازم است، نه نسخهٔ پاک‌شده؛ تگ‌های HTML را فقط از اطراف حذف می‌کنیم
            raw_front = clean_html(fields[0])[0]
            if CLOZE_RE.search(raw_front):
                out.append(_card(dname, raw_front, cleaned[1] if len(cleaned) > 1 else "", tags, "cloze", ord_ + 1))
            continue
        front, back = cleaned[0] if cleaned else "", "\n".join(x for x in cleaned[1:] if x)
        if len(model.get("tmpls", [])) >= 2 and ord_ == 1 and len(cleaned) >= 2:  # «Basic (and reversed card)»
            front, back = cleaned[1], cleaned[0]
        if front and back:
            out.append(_card(dname, front, back, tags))
        if len(out) > MAX_CARDS:
            raise ImportError_(f"حداکثر {MAX_CARDS} کارت در هر بار ورود مجاز است")
    if not out:
        raise ImportError_("هیچ کارتی در این بسته پیدا نشد")
    return out, media


def parse_upload(filename: str, raw: bytes, deck: str) -> tuple[list[dict], int]:
    n = (filename or "").lower()
    if n.endswith(".apkg") or raw[:2] == b"PK":
        return parse_apkg(raw, deck)
    if n.endswith(".json"):
        return parse_json(raw, deck)
    return parse_text(raw, deck)  # txt / csv / tsv و هر متن دیگر
