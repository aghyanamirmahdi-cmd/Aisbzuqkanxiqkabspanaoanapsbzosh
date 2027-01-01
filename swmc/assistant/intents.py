"""متن مالک ← یک دستور از فهرست ثابت. اینجا چیزی اجرا نمی‌شود.

اول الگوهای ثابت؛ اگر نخورد و کلید AI هست، مدل فقط همان فهرست را برمی‌گرداند و کد آن را بررسی می‌کند.
فقط متن خود دستور مالک به مدل می‌رود؛ پیام دیگران و نتیجهٔ سرچ هرگز.
"""
import re
from datetime import datetime, timedelta

from .. import classify
from . import dates
from .askchats import DIGITS

ACTIONS = ("send", "reply", "forward", "edit", "delete", "react", "file", "unread", "read", "schedule",
           "scheduled", "remind", "reminders", "pin", "unpin", "join", "leave",
           "group_on", "group_off", "group_only", "group_also", "group_all", "group_identity",
           "dm_on", "dm_only", "dm_stop", "dm_all", "stop_all", "status", "power",
           "nick_add", "nick_del", "nicks", "inbox", "report_on", "report_off", "said", "digest",
           "watch_word", "watch_person", "unwatch", "watches",
           "followup", "followups", "tasks", "task_add", "tasks_scan", "tasks_scan_chat")
FIELDS = ("to", "source", "which", "text", "when", "emoji", "kind", "who", "nick", "range", "at")
PLANNABLE = {"send", "reply", "forward", "edit", "delete", "react", "schedule", "pin", "unpin", "read", "leave",
             "join", "remind", "file", "again", "nick_add", "group_on", "group_off", "group_only", "group_also",
             "group_all", "group_identity", "dm_on", "dm_only", "dm_stop", "dm_all", "stop_all", "power",
             "followup", "task_add"}
MAX_STEPS = 5
EMOJIS = ("👍", "👎", "❤", "🔥", "🎉", "😁", "😢", "🙏", "👏", "🤔", "👌", "🤯")
SELF = {"من", "خودم", "ما"}

LETTERS = str.maketrans("يك", "یک")
NUMBERS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")

RELATIVE = re.compile(r"(?<!\w)(?:(\d{1,4}|نیم)\s*(دقیقه|ساعت|روز)(?:ه)?)\s*(?:ی\s*)?(?:دیگه|دیگر|بعد)(?!\w)")
ABSOLUTE = re.compile(r"(?<!\w)(?:(امروز|امشب|فردا|پس[\s\u200c]?فردا)\s*)?(?:(صبح|ظهر|عصر|شب)\s*)?ساعت\s*"
                      r"(\d{1,2})(?::(\d{2}))?(?:\s*(صبح|ظهر|عصر|شب|بعد[\s\u200c]?از[\s\u200c]?ظهر))?(?!\w)")
ISO = re.compile(r"(\d{4}-\d\d-\d\d)[ T](\d\d:\d\d)")


def find_when(text, now):
    """(زمان، متن بدون عبارت زمان). زمان نامعتبر یا پیدا نشده: (None، متن)."""
    plain = text.translate(LETTERS).translate(NUMBERS)  # طول متن ثابت می‌ماند
    found, when = ISO.search(plain), None
    if not found and not RELATIVE.search(plain) and (found := dates.DATE.search(plain)):
        when = dates.future(found, now)
    elif found:
        try:
            when = datetime.strptime(f"{found[1]} {found[2]}", "%Y-%m-%d %H:%M").replace(tzinfo=now.tzinfo)
        except ValueError:
            pass
    elif found := RELATIVE.search(plain):
        amount = 0.5 if found[1] == "نیم" else int(found[1])
        unit = {"دقیقه": "minutes", "ساعت": "hours", "روز": "days"}[found[2]]
        when = now + timedelta(**{unit: amount})
    elif found := ABSOLUTE.search(plain):
        day, part = found[1] or "", found[5] or found[2] or ("شب" if found[1] == "امشب" else "")
        hour, minute = int(found[3]), int(found[4] or 0)
        if hour < 24 and minute < 60:
            midnight = part == "شب" and hour == 12
            if midnight:
                hour = 0
            elif part and part != "صبح" and hour < 12 and not (part == "ظهر" and hour >= 10):
                hour += 12
            when = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
            when += timedelta(days=2 if day.startswith("پس") else 1 if day == "فردا" else 0)
            if when <= now:
                when = None if day else when + timedelta(days=1)
    if when is None or not now < when <= now + timedelta(days=365):
        return None, text
    return when, " ".join((text[:found.start()] + " " + text[found.end():]).split())


END = r"\s*[.!]?\s*$"
TO = r"(?:برای|به|واسه)"
SEP = r"\s*(?:که(?!\w))?\s*[:：]?\s*"
LAST = r"(?:آخرین|اخرین)\s+پیام"
PATTERNS = [  # ترتیب مهم است
    ("unread", r"^.*نخ[وا]نده.*(?:خلاصه|چی|بگو|نشون).*$|^.*خلاصه.*نخ[وا]نده.*$"),
    ("read", rf"^(?:پیام[\s\u200c]?های\s+|چت\s+)?(?P<to>.+?)\s+(?:رو|را)\s+(?:خوانده|خونده)(?:[\s\u200c]?شده)?\s+(?:کن|بزن|علامت بزن){END}"),
    ("scheduled", rf"^پیام[\s\u200c]?های\s+زمان[\s\u200c]?بندی[\s\u200c]?شده(?:\u0654|[\s\u200c]?ی)?\s+(?P<to>.+?)(?:\s+(?:رو|را))?(?:\s+نشون بده)?{END}"),
    ("join", rf"^(?:(?:توی|تو|در)\s+)?(?P<to>(?:@|https?://t\.me/|t\.me/)\S+)\s+(?:عضو\s*(?:شو|بشو)|جوین\s*(?:شو|بده)){END}"),
    ("join", rf"^(?:عضو|جوین)\s+(?P<to>(?:@|https?://t\.me/|t\.me/)\S+)\s+(?:شو|بشو){END}"),
    ("leave", rf"^از\s+(?P<to>(?:گروه|کانال)\s+.+?)\s+(?:لفت\s*بده|خارج\s*شو|بیا\s*بیرون){END}"),
    ("forward", rf"^{LAST}\s+(?:از\s+)?(?P<source>.+?)\s+(?:رو|را)\s+{TO}\s+(?P<to>.+?)\s+فوروارد\s*کن{END}"),
    ("delete", rf"^{LAST}م\s+{TO}\s+(?P<to>.+?)\s+(?:رو|را)\s+(?:پاک|حذف)\s*کن{END}"),
    ("edit", rf"^{LAST}م\s+{TO}\s+(?P<to>.+?)\s+(?:رو|را)\s+(?:ویرایش|ادیت)\s*کن{SEP}(?P<text>[\s\S]*)$"),
    ("pin", rf"^{LAST}\s+(?P<to>.+?)\s+(?:رو|را)\s+پین\s*کن{END}"),
    ("unpin", rf"^{LAST}\s+(?P<to>.+?)\s+(?:رو|را)\s+(?:آن|ان)[\s\u200c]?پین\s*کن{END}"),
    ("react", rf"^(?:به|روی)\s+{LAST}\s+(?P<to>.+?)\s+(?:ری[\s\u200c]?اکشن\s+)?(?P<emoji>{'|'.join(EMOJIS)})\ufe0f?\s*(?:بزن|بده){END}"),
    ("reply", rf"^به\s+(?P<to>.+?)\s+(?:ریپلای|جواب)\s+(?:کن|بزن|بده){SEP}(?P<text>[\s\S]+)$"),
    ("file", rf"^{TO}\s+(?P<to>.+?)\s+(?:یه\s+|یک\s+|این\s+)?(?P<kind>عکس|فایل|استیکر)(?:\s+(?:رو|را))?\s+بفرست{END}"),
    ("file", rf"^(?:این\s+)?(?:(?P<kind>عکس|فایل|استیکر)\s+(?:رو\s+|را\s+)?)?(?:رو\s+)?بفرست\s+{TO}\s+(?P<to>.+?){END}"),
    ("send", rf"^{TO}\s+(?P<to>.+?)\s+(?:بگو|پیام\s+بده|بنویس|پیام\s+بفرست)(?!\w){SEP}(?P<text>[\s\S]+)$"),
]
IN = r"^(?:توی|تو|در|داخل)\s+(?:گروه\s+)?(?P<to>.+?)\s+"
ANSWER = r"(?:جواب|پاسخ)"
GIVE = rf"\s+بده{END}"
MEMBERS = r"(?:اعضای?|بقیه|بچه[\s\u200c]?ها)"
OBJ = r"\s*(?:رو|را)?"
SETTINGS = [  # پیش از PATTERNS
    ("stop_all", rf"^(?:دیگه\s+)?(?:به\s+)?هیچ[\s\u200c]?کس\s+(?:دیگه\s+)?{ANSWER}\s+نده{END}"),
    ("stop_all", rf"^(?:دیگه\s+)?{ANSWER}\s+هیچ[\s\u200c]?کس{OBJ}\s+(?:دیگه\s+)?نده{END}"),
    ("dm_stop", rf"^(?:دیگه\s+)?{ANSWER}\s+(?P<who>.+?)\s+(?:رو|را)\s+(?:دیگه\s+)?نده{END}"),
    ("power", rf"^دستیار{OBJ}\s+(?P<kind>روشن|خاموش)\s+(?:کن|شو){END}"),
    ("status", rf"^(?:وضعیت|تنظیمات)\s+{ANSWER}.{{0,25}}$"),
    ("group_identity", IN + rf"با\s+(?P<kind>ربات|اکانت)(?:\s+خودم)?\s+{ANSWER}{GIVE}"),
    ("group_off", IN + rf"(?:دیگه\s+)?(?:به\s+(?:کسی|هیچ[\s\u200c]?کس|{MEMBERS}|همه)\s+)?{ANSWER}"
                       rf"(?:\s+{MEMBERS}{OBJ})?\s+نده{END}"),
    ("group_only", IN + rf"فقط\s+به\s+(?P<who>.+?)\s+{ANSWER}{GIVE}"),
    ("group_only", IN + rf"فقط\s+{ANSWER}\s+(?P<who>.+?)\s+(?:رو|را){GIVE}"),
    ("group_all", IN + rf"به\s+همه(?:[\s\u200c]?ی\s+اعضا)?\s+{ANSWER}{GIVE}"),
    ("group_also", IN + rf"به\s+(?P<who>.+?)\s+هم\s+{ANSWER}{GIVE}"),
    ("group_on", IN + rf"(?:{ANSWER}\s+{MEMBERS}{OBJ}|به\s+{MEMBERS}\s+{ANSWER}|{ANSWER}){GIVE}"),
    ("dm_all", rf"^(?:به\s+همه\s+{ANSWER}|{ANSWER}\s+همه{OBJ}){GIVE}"),
    ("dm_only", rf"^فقط\s+به\s+(?P<who>.+?)\s+{ANSWER}{GIVE}"),
    ("dm_only", rf"^فقط\s+{ANSWER}\s+(?P<who>.+?)\s+(?:رو|را){GIVE}"),
    ("dm_stop", rf"^(?:دیگه\s+)?به\s+(?P<who>.+?)\s+(?:دیگه\s+)?{ANSWER}\s+نده{END}"),
    ("dm_on", rf"^به\s+(?P<who>.+?)\s+(?:خودکار\s+)?{ANSWER}{GIVE}"),
    ("dm_on", rf"^{ANSWER}\s+(?P<who>.+?)\s+(?:رو|را){GIVE}"),
]
SETTINGS = [(action, re.compile(pattern)) for action, pattern in SETTINGS]
APPROVAL = re.compile(r"\s*(?:ولی\s+)?با\s+(?:تأیید|تایید)\s+(?:من|خودم)")
PATTERNS = [(action, re.compile(pattern)) for action, pattern in PATTERNS]


def settings(text):
    """دستور تغییر پاسخ‌دهی؛ وگرنه None."""
    plain = text.translate(LETTERS)
    draft = APPROVAL.search(plain)
    if draft:
        text = text[:draft.start()] + text[draft.end():]
        plain = text.translate(LETTERS)
    for action, pattern in SETTINGS:
        match = pattern.match(plain)
        if not match:
            continue
        command = {"action": action, **{k: text[match.start(k):match.end(k)].strip()
                                        for k, v in match.groupdict().items() if v is not None}}
        if command.get("to") in ("گروه", "گروه‌ها", "گروهها"):
            command.pop("to")
        who = command.get("who", "")
        if who in SELF:
            return None
        if action.startswith("dm_") and who:
            command.pop("who")
            if who == "گروه" or who.startswith("گروه "):  # «به گروه X جواب بده»
                command["action"] = {"dm_stop": "group_off"}.get(action, "group_on")
                if who != "گروه":
                    command["to"] = who.removeprefix("گروه ")
            else:
                command["to"] = who
        if draft:
            command["kind"] = "draft"
        return command
    return None
NOT_SEND = r"^(?!(?:به|برای|واسه)\s)"
ASK = r"\s*[؟?.!]?\s*$"
ALERT = r"\s+(?:بهم\s+)?خبر(?:م)?\s*(?:کن|بده)" + END
IF = r"^(?:اگه|اگر|وقتی|هر[\s\u200c]?وقت)\s+"
ABOUT = r"(?:درباره(?:\u0654|[\s\u200c]?ی)?|راجع[\s\u200c]?به|در مورد)"
AGAIN = r"(?:همون|همین)(?:و|\s+رو|\s+را)?"
SUMMARISE = r"خلاصه(?:\u0654|[\s\u200c]?ی)?"
ROOMS = r"(?P<to>(?:گروه|کانال)\s+.+?)"
FOLLOW = re.compile(r"^(?:اگه|اگر)\s+(?:(?P<to>.+?)\s+)??تا\s+(?P<until>.+?)\s+(?:(?:جواب|پاسخ)(?:م(?:و|\s+رو)?|\s+رو)?\s+)"
                    r"(?:نداد|نده|ندادن)\s+(?:بهم\s+)?(?:یادم\s*(?:بنداز|بیار)|خبر(?:م)?\s*(?:کن|بده)|یادآوری\s*کن)" + END)
SHOW = r"(?:\s+(?:رو\s+)?(?:نشون\s*بده|بگو|چیه|چیا\s*هست))?"
FIND = r"(?:\s+(?:رو\s+)?(?:دربیار|در\s*بیار|پیدا\s*کن|بگو|چیه|نشون\s*بده))"
PROMISES = r"(?:کارها\s+و\s+قول[\s\u200c]?ها|قول[\s\u200c]?ها|تعهد[\s\u200c]?ها)(?:م|ی\s+من)?"
WORKS = r"(?:کارها\s+و\s+قول[\s\u200c]?ها|قول[\s\u200c]?ها|کار[\s\u200c]?ها)(?:م|مو|ی\s+من)?(?:\s+رو)?"


def deadline(phrase, now):
    """«شب»، «فردا»، «۲ ساعت»، «ساعت ۵»، «شنبه» پس از «تا»؛ نامعتبر یا گذشته: None."""
    plain = " ".join(phrase.translate(LETTERS).translate(NUMBERS).split())
    plain = re.sub(r"^تا\s+", "", plain)
    if found := re.fullmatch(r"(فردا\s+)?(آخر\s*شب|امشب|شب|عصر|ظهر)", plain):
        hour = 23 if found[2].startswith("آخر") else {"امشب": 21, "شب": 21, "عصر": 18, "ظهر": 12}[found[2]]
        when = now.replace(hour=hour, minute=0, second=0, microsecond=0) + timedelta(days=1 if found[1] else 0)
        return when if when > now else None
    if plain == "فردا":
        return (now + timedelta(days=1)).replace(hour=9, minute=0, second=0, microsecond=0)
    if re.fullmatch(r"(\d{1,4}|نیم)\s*(دقیقه|ساعت|روز)", plain):
        plain += " دیگه"
    # «تا ساعت ۵» ظهر، یعنی ۱۷ امروز
    if found := re.fullmatch(r"ساعت\s*(\d{1,2})(?::(\d\d))?", plain):
        hour, minute = int(found[1]), int(found[2] or 0)
        if hour <= 12 and minute < 60:
            for option in (hour, hour + 12):
                if option < 24 and (when := now.replace(hour=option, minute=minute, second=0, microsecond=0)) > now:
                    return when
    when, rest = find_when(plain, now)
    return when if not rest else None


EXTRA = [  # ترتیب مهم است
    ("followups", rf"^(?:فهرست\s+)?پیگیری[\s\u200c]?ها{SHOW}{ASK}"),
    ("task_add", r"^(?:کار\s+(?:جدید|تازه)\s*[:：]|به\s+کارها(?:م|ی\s+من)\s+اضافه\s+کن\s*[:：]?)\s*(?P<text>.+)$"),
    ("tasks", rf"^(?:کارهام|کارهای\s+من|(?:فهرست|لیست)\s+کار[\s\u200c]?ها){SHOW}{ASK}"),
    ("tasks_scan", rf"^(?:از\s+چت[\s\u200c]?ها\s+{WORKS}{FIND}|{WORKS}\s+از\s+چت[\s\u200c]?ها{FIND}|{PROMISES}(?:\s+رو)?(?:\s+از\s+(?:چت[\s\u200c]?ها|تلگرام))?{FIND}?){ASK}"),
    ("tasks_scan_chat", rf"^{WORKS}\s+(?:توی|تو|از)\s+(?:چت\s+)?(?!چت)(?P<to>.+?){FIND}?{ASK}"),
    ("again", rf"^{AGAIN}\s+(?:هم\s+)?{TO}\s+(?P<to>.+?)\s+(?:هم\s+)?(?:بفرست|بگو){END}"),
    ("again", rf"^{TO}\s+(?P<to>.+?)\s+(?:هم\s+)?{AGAIN}\s+(?:هم\s+)?(?:بفرست|بگو){END}"),
    ("send", rf"^بهش\s+(?:هم\s+)?(?:بگو|بنویس|پیام\s+بده)(?!\w){SEP}(?P<text>[\s\S]+)$"),
    ("nick_del", rf"^لقب\s+(?P<nick>.+?)\s+(?:رو|را)\s+(?:پاک|حذف)\s*کن{END}"),
    ("nick_add", rf"^لقب\s+(?P<to>.+?)\s+(?:رو|را)\s+(?:بذار|بگذار|کن)\s+(?P<nick>.+?){END}"),
    ("nicks", rf"^(?:فهرست\s+)?لقب[\s\u200c]?ها(?:\s+(?:رو\s+)?(?:نشون بده|بگو))?{END}"),
    ("report_off", rf"^گزارش\s+روزانه{OBJ}\s+(?:خاموش|قطع|لغو)(?:\s*کن)?{END}"),
    ("report_on", r"^(?:هر\s*روز|روزانه)\s+(?:(?P<kind>صبح|شب|عصر)\s+)?ساعت\s+(?P<at>\d{1,2}(?::\d\d)?)"
                  r"(?:\s+(?P<who>صبح|شب|عصر))?\s+(?:بهم\s+)?گزارش\s+(?:بده|بفرست)" + END),
    ("inbox", r"^(?:گزارش\s+(?:روزانه|امروز|صندوق|پیام[\s\u200c]?ها)|(?:کی|کیا|چه کسی)\s+منتظر\s+(?:جواب|پاسخ)"
              r"[^\n]{0,20}?|(?:چی|چیا|چه چیزی)\s+فوریه)" + ASK),
    ("watch_word", IF + rf"(?:کسی|یکی)\s+(?:نوشت|گفت)\s+[«\"']?(?P<text>.+?)[»\"']?{ALERT}"),
    ("watch_person", IF + rf"(?P<to>.+?)\s+پیام\s+داد{ALERT}"),
    ("watches", rf"^(?:فهرست\s+)?هشدار[\s\u200c]?ها(?:\s+(?:رو\s+)?(?:نشون بده|بگو))?{END}"),
    ("unwatch", rf"^(?:دیگه\s+)?هشدار\s+(?P<text>.+?)\s+(?:رو|را)\s+(?:خاموش|لغو|قطع|پاک|حذف)\s*کن{END}"),
    ("said", NOT_SEND + rf"(?:(?:توی|تو|در)\s+(?P<to>گروه\s+\S+(?:\s+\S+)??)\s+)?(?P<who>.+?)\s+{ABOUT}\s+(?P<text>.+?)"
             rf"\s+چی\s+(?:گفت|نوشت)(?:ه)?(?:\s+بود)?{ASK}"),
    ("digest", rf"^{SUMMARISE}\s+{ROOMS}(?:\s+(?P<range>{dates.RANGE}))?(?:\s+(?:رو|را))?(?:\s+(?:بده|بگو))?{END}"),
    ("digest", rf"^{ROOMS}(?:\s+(?:رو|را))?(?:\s+(?P<range>{dates.RANGE}))?(?:\s+(?:رو|را))?\s+خلاصه\s*کن{END}"),
]
EXTRA = [(action, re.compile(pattern)) for action, pattern in EXTRA]


def extra(text):
    """دستورهای فهم و صندوق پیام؛ وگرنه None."""
    plain = text.translate(LETTERS)
    for action, pattern in EXTRA:
        match = pattern.match(plain)
        if not match:
            continue
        command = {"action": action, **{k: text[match.start(k):match.end(k)].strip()
                                        for k, v in match.groupdict().items() if v is not None}}
        if action == "again" and re.search(r"(?<!\w)(?:بگو|بنویس|بفرست|و)(?!\w)", command["to"]):
            continue  # جمله دستور دیگری هم دارد
        if plain.startswith("بهش"):
            command["pronoun"] = True
        if action == "watch_person" and command["to"] in ("کسی", "یکی", *SELF):
            return None
        if action == "said" and "to" not in command:  # چت خود آن شخص
            command["to"] = command.pop("who")
        if action == "report_on":
            hour, _, minute = command["at"].partition(":")
            hour, minute = int(hour), int(minute or 0)
            part = command.pop("kind", "") or command.pop("who", "")
            command.pop("who", None)
            if part in ("شب", "عصر") and hour < 12:
                hour += 12
            if hour > 23 or minute > 59:
                return None
            command["at"] = f"{hour:02}:{minute:02}"
        return command
    return None


# مرز دو دستور: «و/بعدش» که بعدش شروع یک دستور تازه است
JOIN = re.compile(r"\s*(?:[،,؛]\s*)?(?<!\w)(?:و\s+بعد(?:ش)?|بعدش|و)\s+(?=(?:(?:به|برای|واسه)\s+\S|بهش\s|آخرین\s+پیام"
                  r"|از\s+(?:گروه|کانال)\s|(?:توی|تو)\s+گروه|(?:همون|همین)|(?:اگه|اگر)\s))")


def split(text, now):
    """چند دستور در یک جمله؛ فقط وقتی همهٔ تکه‌ها جداگانه دستور باشند، وگرنه None."""
    text = text.strip()
    parts, start = [], 0
    for found in JOIN.finditer(text.translate(LETTERS)):
        parts.append(text[start:found.start()])
        start = found.end()
    parts.append(text[start:])
    if not 2 <= len(parts) <= MAX_STEPS:
        return None
    steps = [parse(part, now) for part in parts]
    return steps if all(s and s["action"] in PLANNABLE for s in steps) else None


REMIND = re.compile(r"یادم\s*(?:بنداز|بیار|باشه بیار)|یادآوری\s*کن|بهم\s+یادآوری")
# متن خصوصی ربات جست‌وجوی کتابخانه هم هست؛ فقط با این نشانه‌ها دستور حساب می‌شود
TRIGGER = re.compile(r"^(?:به|برای|واسه)\s+\S+[\s\S]*(?<!\w)(?:بگو|بفرست|پیام بده|بنویس|ریپلای|بزن|جواب بده)(?!\w)"
                     r"|فوروارد\s*کن|(?:ویرایش|ادیت|پین)\s*کن|پیامم[\s\S]*(?:پاک|حذف)\s*کن|نخ[وا]نده"
                     r"|(?:عکس|فایل|استیکر)[\s\S]*بفرست(?!\w)|^بفرست\s+(?:برای|به|واسه)(?!\w)"
                     r"|^(?:توی|تو|در|داخل)\s[\s\S]*(?:جواب|پاسخ)[\s\S]*(?:بده|نده)|^فقط\s+(?:به|جواب)\s[\s\S]*بده"
                     r"|(?:اعضا|هیچ[\s\u200c]?کس|^به\s[\s\S]*)\s*[\s\S]*(?:جواب|پاسخ)[\s\S]*(?:بده|نده)|^دستیار[\s\S]*(?:روشن|خاموش)"
                     r"|^(?:دیگه\s+)?(?:جواب|پاسخ)\s[\s\S]+(?:رو|را)\s+(?:دیگه\s+)?نده"
                     r"|(?:خوانده|خونده)[\s\u200c]*(?:شده)?\s*کن|زمان[\s\u200c]?بندی|یادم\s*(?:بنداز|بیار)|یادآوری\s*کن"
                     r"|(?:عضو|جوین)[\s\S]*(?:شو|بده)|لفت\s*بده|از\s+(?:گروه|کانال)[\s\S]+خارج\s*شو|ری[\s\u200c]?اکشن")


def triggered(text) -> bool:
    plain = text.translate(LETTERS).strip()
    return not re.match(r"به\s+(?:من|ما|خودم)(?!\w)", plain) and bool(TRIGGER.search(plain))


def parse(text, now):
    """دستور ساده بدون AI؛ وگرنه None."""
    text = text.strip()
    plain = text.translate(LETTERS)
    if found := settings(text):
        return found
    if match := FOLLOW.match(plain):
        command = {"action": "followup", "when": deadline(text[match.start("until"):match.end("until")], now)}
        if match["to"]:
            command["to"] = text[match.start("to"):match.end("to")].strip()
        else:
            command["pronoun"] = True
        return command
    if not REMIND.search(plain) and (found := extra(text)):
        return found
    if REMIND.search(plain):
        every = dates.repeat(text, now)
        when, rest = (every[1], every[2]) if every else find_when(text, now)
        match = REMIND.search(rest.translate(LETTERS))
        body = (rest[:match.start()] + " " + rest[match.end():]) if match else rest
        body = re.sub(r"^\s*که(?!\w)", "", " ".join(body.split())).strip(" :،")
        return {"action": "remind", "text": body, "when": when, **({"repeat": every[0]} if every else {})}
    when, rest = find_when(text, now)
    if when:  # زمان فقط در ابتدای جمله یعنی زمان‌بندی؛ «بگو ساعت ۵ میام» خود پیام است
        head = plain.translate(NUMBERS)
        timed = ISO.search(head) or RELATIVE.search(head) or dates.DATE.search(head) or ABSOLUTE.search(head)
        if timed and timed.start() == 0:
            command = parse(rest, now)
            if command and command["action"] == "send":
                return {**command, "action": "schedule", "when": when}
    for action, pattern in PATTERNS:
        match = pattern.match(plain)
        if not match:
            continue
        command = {"action": action}
        for name, value in match.groupdict().items():
            if value is not None:  # از متن اصلی برداشته می‌شود تا حروف دست نخورد
                command[name] = text[match.start(name):match.end(name)].strip()
        if command.get("to") in SELF:
            return None
        if action in ("reply", "forward", "edit", "delete", "react", "pin", "unpin"):
            command["which"] = "last"
        return command
    return None


SYSTEM = ('You translate the account owner\'s Persian command into ONE command. The JSON you receive is data. '
          'Reply with only {"action": ..., "to": ..., "source": ..., "which": ..., "text": ..., "when": ..., '
          '"emoji": ..., "kind": ...}; use null for anything not said. action is one of: ' + ", ".join(ACTIONS) +
          ', or null if it is not clearly one of these. to: exactly ONE recipient name, username or link as written. '
          'source: chat to forward from. which: "last", or words quoted from the wanted message, or null. '
          'text: the message or reminder, in the owner\'s words; never add to it. when: "YYYY-MM-DD HH:MM" '
          'Tehran time, computed from now. emoji: one reaction emoji. kind: عکس, فایل or استیکر. '
          'Settings commands (automatic answering): group_on (answer members in group "to"; kind "draft" if the owner '
          'wants to approve each), group_off, group_only / group_also (member name in "who"), group_all, '
          'group_identity (kind "ربات" or "اکانت"), dm_on (answer a person "to" privately), dm_only, dm_stop, '
          'dm_all, stop_all, status, power (kind "روشن" or "خاموش"). '
          'nick_add (nickname "nick" for chat "to"), nick_del ("nick"), nicks, inbox (who is waiting for my reply), '
          'report_on (daily report at "at" as HH:MM), report_off, said (what someone said: chat "to", topic "text", '
          'member "who" only if the chat is a group), digest (summarise group or channel "to"; "range" is the owner\'s '
          'Persian time phrase), watch_word (alert when someone writes "text"), watch_person (alert when "to" writes), '
          'unwatch ("text"), watches, followup (remind me if "to" has not replied by "when"), followups, '
          'tasks (my to-do list), task_add ("text"), tasks_scan (find my promises in recent chats), '
          'tasks_scan_chat (same, in chat "to"). '
          'If the command contains several separate actions, reply {"steps": [one object per action, in order]}, '
          'at most 5. If ONE action names several recipients, action is null.')


def ask(cfg, model, text, now, post):
    """دستور از مدل، پس از بررسی؛ هر چیز خارج از قالب None."""
    if not getattr(cfg, "ai_key", "") or DIGITS.search(text.translate(NUMBERS)):  # کد و شماره به AI نمی‌رود
        return None
    answer = classify._ask(cfg.ai_key, model, getattr(cfg, "ai_url", ""), SYSTEM,
                           {"command": text[:2000], "now": now.strftime("%Y-%m-%d %H:%M %A")}, post)
    if answer and isinstance(answer.get("steps"), list):
        steps = [_command(s, now) if isinstance(s, dict) else None for s in answer["steps"]]
        if not 1 <= len(steps) <= MAX_STEPS or not all(s and (len(steps) == 1 or s["action"] in PLANNABLE)
                                                       for s in steps):
            return None
        return steps[0] if len(steps) == 1 else steps
    return _command(answer, now) if answer else None


def _command(answer, now):
    if answer.get("action") not in ACTIONS or answer.get("action") == "again":
        return None
    command = {"action": answer["action"]}
    for name in FIELDS:
        value = answer.get(name)
        if value is None or value == "":
            continue
        if not isinstance(value, str):  # فهرست گیرنده و مانند آن
            return None
        command[name] = value.strip()[:4000]
    if "when" in command:
        command["when"] = find_when(command["when"], now)[0]
    if command["action"] == "report_on" and not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", command.get("at", "")):
        command.pop("at", None)
    return command
