"""تشخیص درسِ ویس: یک تکه از وسط صدا با اکانت آرشیو برای ربات تبدیل‌به‌متن فرستاده می‌شود.

اگر کلید هوش مصنوعی تنظیم باشد، تکه برای سرویس تبدیل گفتار فرستاده می‌شود (/aivoice off خاموشش می‌کند)
و ربات‌های تلگرامی پشتیبان‌اند. فقط همان تکه بیرون می‌رود. متن کامل ذخیره نمی‌شود؛
فقط واژه‌های شناخته‌شدهٔ واژه‌نامه به کلیدواژه‌های منبع اضافه می‌شوند. چیزی خودکار منتشر نمی‌شود.
"""
import asyncio
import logging
import os
import re
import shutil
import subprocess
import tempfile
import time
from collections import Counter

from . import subsystem_manager
from . import catalog, classify, lexicon, media, tags, transcribe
from .logsafe import redact

log = logging.getLogger("swmc.voice")
CLIP = 60  # ثانیه
MAX_BYTES = 300 * 1024 * 1024
# انتظار: اگر ربات هیچ واکنشی نشان ندهد زود سراغ بعدی می‌رویم؛ اگر «در حال پردازش» گفت بیشتر صبر می‌کنیم
FIRST_WAIT = 45  # به‌اضافهٔ طول تکه
MAX_WAIT = 300  # به‌اضافهٔ طول تکه
SETTLE = 12  # پاسخ باید این مدت ثابت بماند (ربات‌ها پیام را ویرایش می‌کنند)
POLL = 4
MIN_WORDS = 12  # «در حال پردازش…» و مانند آن متن حساب نمی‌شود
BOT_GAP = 40  # فاصلهٔ دو ارسال به یک ربات
ACCOUNT_GAP = 10  # فاصلهٔ هر دو ارسالِ اکانت، تا محدود نشود
REST = 60  # استراحت اضافهٔ رباتی که جواب نداد؛ پاسخ دیررسیده با تکهٔ بعدی قاطی نشود
WORKERS = 3  # بیشترین ویسِ هم‌زمان
TICK = 3
TRIES = 3
API_PAUSE = 600  # ثانیه؛ وقتی سرویس در دسترس نیست
HAS_KEY = False  # main هنگام شروع تنظیم می‌کند


class ApiDown(Exception):
    seconds = API_PAUSE


class Pacer:
    """هر ربات در هر لحظه فقط یک تکه دارد و ارسال‌ها فاصله دارند."""

    def __init__(self, clock=time.monotonic):
        self.clock, self.locks, self.ready, self.next_send = clock, {}, {}, 0.0

    def lock(self, bot):
        return self.locks.setdefault(bot, asyncio.Lock())

    def busy(self, bot) -> bool:
        return self.lock(bot).locked()

    async def turn(self, bot, gap, sleep):
        """با lock ربات گرفته‌شده: تا رسیدن نوبت صبر می‌کند و نوبت را رزرو می‌کند."""
        now = self.clock()
        at = max(now, self.ready.get(bot, 0.0), self.next_send)
        self.next_send = at + ACCOUNT_GAP
        self.ready[bot] = at + gap
        if at > now:
            await sleep(at - now)

    def rest(self, bot):
        self.ready[bot] = max(self.ready.get(bot, 0.0), self.clock() + REST)


def _get(conn, key, default=""):
    row = conn.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
    return row[0] if row else default


def _set(conn, actor, key, value):
    with conn:
        conn.execute("INSERT OR REPLACE INTO settings VALUES(?,?)", (key, value))
        catalog._audit(conn, actor, "setting." + key, "settings", value=value)


def bots(conn) -> list:
    return _get(conn, "voice_bots").split()


def clip_seconds(conn) -> int:
    return int(_get(conn, "voice_clip", str(CLIP)))


def bot_gap(conn) -> int:
    return int(_get(conn, "voice_gap", str(BOT_GAP)))


def api_on(conn) -> bool:
    return HAS_KEY and _get(conn, "voice_api") != "off"


def api_model(conn) -> str:
    return _get(conn, "voice_model") or transcribe.MODEL


def api_command(conn, actor, args) -> str:
    """/aivoice [on | off | model نام]"""
    if args[:1] in (["on"], ["off"]):
        _set(conn, actor, "voice_api", args[0])
    elif args[:1] == ["model"]:
        _set(conn, actor, "voice_model", args[1])
    elif args:
        raise ValueError("دستور: /aivoice on | off | model نام")
    state = "روشن" if api_on(conn) else "خاموش" if HAS_KEY else "کلید GAPGPT_API_KEY تنظیم نشده"
    error = _get(conn, "voice_api_error")
    return "\n".join([f"تبدیل ویس با API: {state}", f"مدل: {api_model(conn)}", f"در صف: {waiting_count(conn)}"]
                     + ([f"آخرین خطا: {error}"] if error else [])
                     + ["آزمایش: روی یک ویس ریپلای کنید و /aivoice test بزنید."])


def _note_error(conn, text):
    with conn:
        conn.execute("INSERT OR REPLACE INTO settings VALUES('voice_api_error',?)", (text[:200],))


def parse_bot(ref) -> str:
    """@name یا لینک t.me/name؛ نام کاربری ربات‌ها به bot ختم می‌شود."""
    match = re.fullmatch(r"(?:@|(?:https?://)?t\.me/)?([A-Za-z][A-Za-z0-9_]{2,31})/?(?:\?.*)?", ref.strip())
    if not match or not match[1].lower().endswith("bot"):
        raise ValueError(f"«{ref}» لینک یا آیدی ربات نیست (باید به bot ختم شود)")
    return "@" + match[1]


def command(conn, actor, args) -> str:
    """/voicebot [@a @b | off | time ثانیه | gap ثانیه | retry]"""
    if args[:1] == ["off"]:
        _set(conn, actor, "voice_bots", "")
    elif args[:1] == ["time"]:
        seconds = int(args[1])
        if not 15 <= seconds <= 600:
            raise ValueError("طول تکه بین ۱۵ تا ۶۰۰ ثانیه است")
        _set(conn, actor, "voice_clip", str(seconds))
    elif args[:1] == ["gap"]:
        seconds = int(args[1])
        if not 10 <= seconds <= 600:
            raise ValueError("فاصلهٔ ارسال بین ۱۰ تا ۶۰۰ ثانیه است")
        _set(conn, actor, "voice_gap", str(seconds))
    elif args[:1] == ["retry"]:
        with conn:
            conn.execute("DELETE FROM voice_jobs WHERE status!='done'")
    elif args:
        _set(conn, actor, "voice_bots", " ".join(dict.fromkeys(map(parse_bot, args))))
    recent = conn.execute("SELECT resource_id,note FROM voice_jobs ORDER BY updated_at DESC LIMIT 8").fetchall()
    return "\n".join(
        [f"ربات‌ها: {' '.join(bots(conn)) or 'خاموش'}", f"طول تکه: {clip_seconds(conn)} ثانیه",
         f"فاصلهٔ ارسال به هر ربات: {bot_gap(conn)} ثانیه", f"در صف: {waiting_count(conn)}",
         "دستورها: /voicebot @آیدی‌ربات | off | time 60 | gap 40 | retry"]
        + [f"منبع {rid}: {note}" for rid, note in recent])


_PENDING = ("FROM resources r JOIN archive_objects a ON a.resource_id=r.id AND a.role='primary' "
            "LEFT JOIN voice_jobs v ON v.resource_id=r.id "
            "WHERE r.deleted_at IS NULL AND (lower(COALESCE(r.mime_type,'')) LIKE 'audio/%' OR ("
            "lower(COALESCE(r.mime_type,'')) NOT LIKE 'video/%' AND ("
            + " OR ".join(f"lower(r.file_name) LIKE '%{e}'" for e in media.AUDIO_EXT) + "))) ")


def next_resource(conn, now, skip=()):
    """ویس بعدی: آرشیوشده، پاک‌نشده و هنوز بررسی‌نشده یا نوبت تلاش دوباره."""
    rows = conn.execute(f"SELECT r.id {_PENDING} AND (v.resource_id IS NULL OR (v.status='retry' AND v.next_at<=?)) "
                        "ORDER BY r.id DESC LIMIT ?", (now, len(skip) + 1)).fetchall()
    return next((r[0] for r in rows if r[0] not in skip), None)


def waiting_count(conn) -> int:
    return conn.execute(f"SELECT COUNT(*) {_PENDING} AND (v.resource_id IS NULL OR v.status='retry')").fetchone()[0]


def pending(conn, rid) -> bool:
    """متنِ این ویس هنوز در راه است."""
    return bool(bots(conn) or api_on(conn)) and conn.execute(
        f"SELECT 1 {_PENDING} AND r.id=? AND (v.resource_id IS NULL OR v.status='retry')", (rid,)).fetchone() is not None


def ffmpeg_path() -> str:
    found = shutil.which("ffmpeg")
    if found:
        return found
    import imageio_ffmpeg  # روی سرورهای بدون ffmpeg

    return imageio_ffmpeg.get_ffmpeg_exe()


def cut_middle(source, target, seconds, start=None):
    """تکه‌ای به طول seconds از وسط صدا، به صورت OGG/Opus."""
    exe = ffmpeg_path()
    probe = subprocess.run([exe, "-hide_banner", "-i", source], capture_output=True, text=True,
                           errors="replace", timeout=60).stderr
    found = re.search(r"Duration: (\d+):(\d+):(\d+(?:\.\d+)?)", probe)
    length = int(found[1]) * 3600 + int(found[2]) * 60 + float(found[3]) if found else 0
    start = max(0.0, (length - seconds) / 2) if start is None else start
    codec = "libmp3lame" if target.endswith(".mp3") else "libopus"
    subprocess.run([exe, "-nostdin", "-loglevel", "error", "-y", "-ss", f"{start:.2f}", "-i", source,
                    "-t", str(seconds), "-vn", "-ac", "1", "-ar", "16000" if codec == "libmp3lame" else "48000",
                    "-c:a", codec, "-b:a", "32k", target],
                   check=True, capture_output=True, timeout=300)


async def _text_of(client, message) -> str:
    """متن پیام، یا محتوای فایل txt که بعضی ربات‌ها می‌فرستند."""
    file = getattr(message, "file", None)
    if file is not None and (getattr(file, "ext", "") or "").lower() == ".txt" and file.size <= 1024 * 1024:
        data = await client.download_media(message, file=bytes)
        return data.decode("utf-8-sig", "replace")
    return message.message or ""


async def ask(client, bot, path, sleep=asyncio.sleep, clip=CLIP):
    """تکه را می‌فرستد و متن پاسخ را برمی‌گرداند؛ «» یعنی پاسخی نیامد."""
    sent = await client.send_file(bot, path, voice_note=True)
    best, stable, waited, alive = "", 0, 0, False
    while waited < (MAX_WAIT if alive else FIRST_WAIT) + clip:
        await sleep(POLL)
        waited += POLL
        texts = []
        async for message in client.iter_messages(bot, limit=20, min_id=sent.id):
            if message.out or getattr(message, "reply_to_msg_id", None) not in (None, sent.id):
                continue  # پاسخ دیررسیدهٔ تکهٔ قبلی
            alive = True
            text = await _text_of(client, message)
            if len(text.split()) >= MIN_WORDS:
                texts.append(text)
        current = "\n".join(reversed(texts))  # متن بلند گاهی چند پیام می‌شود
        stable = stable + POLL if current and current == best else 0
        best = current
        if stable >= SETTLE:
            break
    return best


def keywords(text, table, top=30) -> str:
    """واژه‌های واژه‌نامه که در متن آمده‌اند؛ ترکیب‌ها با _ (مثل کلیدواژهٔ PDF)."""
    counts = Counter(lexicon.phrases(text, table))
    return " ".join(phrase.replace(" ", "_") for phrase, _ in counts.most_common(top))


def _record(conn, rid, status, note, next_at=0):
    with conn:
        conn.execute(
            "INSERT INTO voice_jobs(resource_id,status,tries,next_at,note,updated_at) VALUES(?,?,1,?,?,?) "
            "ON CONFLICT(resource_id) DO UPDATE SET status=excluded.status, tries=tries+1, "
            "next_at=excluded.next_at, note=excluded.note, updated_at=excluded.updated_at",
            (rid, status, next_at, note[:300], time.time()))


def apply(conn, rid, text) -> str:
    """متن را بررسی می‌کند، کلیدواژه‌ها را ذخیره می‌کند و خلاصهٔ نتیجه را برمی‌گرداند."""
    found = keywords(text, lexicon.index(conn))
    old = conn.execute("SELECT keywords FROM resources WHERE id=?", (rid,)).fetchone()[0]
    catalog._update(conn, 0, rid, "keywords", " ".join(dict.fromkeys(f"{old} {found}".split())))
    percent = list(classify.chances(conn, rid).items())[:3]
    with conn:  # با متن تازه، نام و پوشه دوباره بررسی می‌شود
        conn.execute("DELETE FROM enrich WHERE resource_id=?", (rid,))
    node, hashtags, bare = conn.execute("SELECT node_id,tags,bare FROM resources WHERE id=?", (rid,)).fetchone()
    inbox = conn.execute("SELECT 1 FROM sources WHERE folder_id=?", (node,)).fetchone()
    moved = ""
    # همان قانون PDF: فقط فایلِ ری‌اکشنِ خودکار که هنوز در پوشهٔ منبع است
    if bare and inbox and tags.folder_for(conn, hashtags, None) is None:
        picks = classify.local(conn, rid, top=1)
        if picks and picks[0] != node:
            catalog.move_resource(conn, 0, rid, picks[0])
            moved = f" → پوشه {picks[0]}"
    return ("، ".join(f"{s} {v:.0f}٪" for s, v in percent) or "درس مشخص نشد") + moved


async def _by_api(conn, rid, source, folder, api):
    """وسط فایل، و اگر واژهٔ درسی نداشت ابتدای آن (استاد معمولاً موضوع را اول می‌گوید)."""
    key, url = api
    heard = False
    for number, start in enumerate((None, 0.0)):
        clip = os.path.join(folder, f"api{number}.mp3")
        await asyncio.to_thread(cut_middle, source, clip, clip_seconds(conn), start)
        with open(clip, "rb") as file:
            data = file.read()
        text = await asyncio.to_thread(transcribe.text, key, url, api_model(conn), data)
        _note_error(conn, "")
        if keywords(text, lexicon.index(conn)):
            return apply(conn, rid, text)
        heard = heard or bool(text)
    return "متن گرفته شد ولی درس مشخص نشد" if heard else ""


async def process(conn, client, rid, sleep=asyncio.sleep, pacer=None, api=None):
    pacer = pacer or Pacer()
    tried = conn.execute("SELECT tries FROM voice_jobs WHERE resource_id=?", (rid,)).fetchone()
    tried = tried[0] if tried else 0
    try:
        chat, message_id = conn.execute(
            "SELECT chat_id,message_id FROM archive_objects WHERE resource_id=? AND role='primary'", (rid,)).fetchone()
        message = await client.get_messages(chat, ids=message_id)
        if message is None or message.file is None:
            return _record(conn, rid, "failed", "فایل در آرشیو پیدا نشد")
        if (message.file.size or 0) > MAX_BYTES:
            return _record(conn, rid, "failed", "فایل بزرگ‌تر از حد مجاز است")
        with tempfile.TemporaryDirectory() as folder:
            source, clip = os.path.join(folder, "source"), os.path.join(folder, "clip.ogg")
            await client.download_media(message, file=source)
            if api and api_on(conn):
                try:
                    note = await _by_api(conn, rid, source, folder, api)
                    if note:
                        return _record(conn, rid, "done", note)
                except Exception as error:
                    log.warning("voice api %s: %s", rid, redact(error))
                    _note_error(conn, redact(f"{type(error).__name__}: {error}"))
                    if not bots(conn):  # خرابی سرویس نوبت‌های فایل را نمی‌سوزاند
                        if transcribe.unavailable(error):
                            raise ApiDown(str(error))
                        raise
            left = bots(conn)
            if left:
                await asyncio.to_thread(cut_middle, source, clip, clip_seconds(conn))  # اگر یکی جواب نداد، ربات بعدی
            while left:
                bot = min(left, key=lambda b: (pacer.busy(b), pacer.ready.get(b, 0.0)))  # رباتِ آزاد و زودتر آماده
                left.remove(bot)
                try:
                    async with pacer.lock(bot):
                        await pacer.turn(bot, bot_gap(conn), sleep)
                        text = await ask(client, bot, clip, sleep, clip_seconds(conn))
                        if not text:
                            pacer.rest(bot)
                except Exception as error:
                    if type(error).__name__ == "FloodWaitError":
                        raise
                    log.warning("voice %s %s: %s", rid, bot, redact(error))
                    continue
                # پیام تبلیغ یا «عضو شوید» واژهٔ درسی ندارد؛ ربات بعدی امتحان می‌شود
                if keywords(text, lexicon.index(conn)):
                    return _record(conn, rid, "done", apply(conn, rid, text))
        raise TimeoutError("متنِ دارای واژهٔ درسی به دست نیامد")
    except Exception as error:
        if type(error).__name__ == "FloodWaitError" or isinstance(error, ApiDown):
            raise
        log.warning("voice %s: %s", rid, redact(error))
        status = "retry" if tried + 1 < TRIES else "failed"
        _record(conn, rid, status, redact(f"{type(error).__name__}: {error}"), time.time() + 600)


async def run_forever(conn, client, sleep=asyncio.sleep, pacer=None, api=None):
    """کنار Worker آرشیو؛ چند ویس هم‌زمان: هر ربات یکی، و یکی هم در حال دانلود و برش برای نوبت بعد."""
    pacer = pacer or Pacer()
    running, pause_until = {}, 0.0
    try:
        while True:
            for rid, task in list(running.items()):
                if task.done():
                    del running[rid]
                    error = task.exception()
                    if error:  # FloodWait: همه صبر می‌کنند
                        pause_until = time.monotonic() + getattr(error, "seconds", 60) + 1
                        log.warning("voice: %s", redact(error))
            try:
                count = len(bots(conn))
                limit = min(WORKERS, count + 1) if count else int(bool(api) and api_on(conn))
                while subsystem_manager.enabled(conn, "library") and len(running) < limit and time.monotonic() >= pause_until:
                    rid = next_resource(conn, time.time(), running)
                    if rid is None:
                        break
                    running[rid] = asyncio.create_task(process(conn, client, rid, sleep, pacer, api))
            except Exception as error:
                log.warning("voice: %s", redact(error))
            await sleep(TICK)
    finally:
        for task in running.values():
            task.cancel()
