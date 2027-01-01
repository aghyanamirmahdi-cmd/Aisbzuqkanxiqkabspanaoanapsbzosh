"""تاریخ شمسی، روز هفته و بازهٔ زمانی؛ همه با کد، بدون AI."""
import re
from datetime import date, timedelta

MONTHS = ("فروردین", "اردیبهشت", "خرداد", "تیر", "مرداد", "شهریور", "مهر", "آبان", "آذر", "دی", "بهمن", "اسفند")
# date.weekday(): دوشنبه = ۰
WEEKDAYS = (("دوشنبه", r"دو[\s\u200c]?شنبه", 0), ("سه‌شنبه", r"سه[\s\u200c]?شنبه", 1),
            ("چهارشنبه", r"چهار[\s\u200c]?شنبه", 2), ("پنجشنبه", r"پنج[\s\u200c]?شنبه", 3), ("جمعه", "جمعه", 4),
            ("یکشنبه", r"یک[\s\u200c]?شنبه", 6), ("شنبه", "شنبه", 5))
MONTH = "|".join(MONTHS)
WEEKDAY = "|".join(p for _, p, _ in WEEKDAYS)
DAY = (rf"(?<![\w\u200c])(?:(?P<day>\d{{1,2}})(?:[\s\u200c]?ا?م)?\s+(?P<month>{MONTH})(?:\s+ماه)?(?:\s+(?P<year>1[34]\d\d))?"
       rf"|(?P<ny>1[34]\d\d)/(?P<nm>\d{{1,2}})/(?P<nd>\d{{1,2}})"
       rf"|(?P<weekday>{WEEKDAY})(?:\u0654|[\s\u200c]?ی(?!\w))?(?:\s+(?:بعد|آینده|دیگه)(?!\w))?)(?![\w\u200c])")
DATE = re.compile(DAY + r"(?:\s+(?:(?P<part>صبح|ظهر|عصر|شب)\s+)?ساعت\s*(?P<hour>\d{1,2})(?::(?P<minute>\d\d))?"
                        r"(?:\s*(?P<after>صبح|ظهر|عصر|شب|بعد[\s\u200c]?از[\s\u200c]?ظهر))?(?!\w))?")
ONE = re.compile(DAY)
NUMBERS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")
DEFAULT_HOUR = 9


def to_jalali(value) -> tuple:
    gy, gm, gd = value.year, value.month, value.day
    later = gy + 1 if gm > 2 else gy
    days = (355666 + 365 * gy + (later + 3) // 4 - (later + 99) // 100 + (later + 399) // 400 + gd
            + (0, 31, 59, 90, 120, 151, 181, 212, 243, 273, 304, 334)[gm - 1])
    jy = -1595 + 33 * (days // 12053)
    days %= 12053
    jy += 4 * (days // 1461)
    days %= 1461
    if days > 365:
        jy += (days - 1) // 365
        days = (days - 1) % 365
    if days < 186:
        return jy, 1 + days // 31, 1 + days % 31
    return jy, 7 + (days - 186) // 30, 1 + (days - 186) % 30


def from_jalali(year, month, day):
    """تاریخ نامعتبر: None."""
    if not (1300 <= year <= 1500 and 1 <= month <= 12 and 1 <= day <= 31):
        return None
    y = year + 1595
    days = (-355668 + 365 * y + (y // 33) * 8 + ((y % 33) + 3) // 4 + day
            + ((month - 1) * 31 if month < 7 else (month - 7) * 30 + 186))
    result = date.fromordinal(days - 365)  # مبدأ الگوریتم یک سال پیش از سال ۱ میلادی است
    return result if to_jalali(result) == (year, month, day) else None


def label(when) -> str:
    year, month, day = to_jalali(when)
    name = next(n for n, _, w in WEEKDAYS if w == when.weekday())
    return f"{name} {day} {MONTHS[month - 1]} {year}"


def day_of(match, today, past=False):
    """روز یک تطبیق. past برای بازه‌های گذشته (خلاصه)، وگرنه آینده."""
    if match["weekday"]:
        wanted = next(w for _, p, w in WEEKDAYS if re.fullmatch(p, match["weekday"]))
        if past:
            return today - timedelta(days=(today.weekday() - wanted) % 7)
        return today + timedelta(days=(wanted - today.weekday()) % 7 or 7)
    if match["ny"]:
        return from_jalali(int(match["ny"]), int(match["nm"]), int(match["nd"]))
    month, day = MONTHS.index(match["month"]) + 1, int(match["day"])
    year = int(match["year"] or to_jalali(today)[0])
    found = from_jalali(year, month, day)
    if found and not match["year"]:
        if past and found > today:
            found = from_jalali(year - 1, month, day)
        elif not past and found < today:
            found = from_jalali(year + 1, month, day)
    return found


def future(match, now):
    """زمان آینده از تطبیق DATE؛ ساعت نگفته ۹ صبح (در تأیید نشان داده می‌شود)."""
    day = day_of(match, now.date())
    hour, minute = int(match["hour"] or DEFAULT_HOUR), int(match["minute"] or 0)
    if not day or hour > 23 or minute > 59:
        return None
    part = match["after"] or match["part"] or ""
    if part and part != "صبح" and hour < 12 and not (part == "ظهر" and hour >= 10):
        hour = 0 if part == "شب" and hour == 12 else hour + 12
    return now.replace(year=day.year, month=day.month, day=day.day, hour=hour % 24, minute=minute,
                       second=0, microsecond=0)


RECENT = re.compile(r"(\d{1,3})\s+(ساعت|روز)[\s\u200c]*(?:ی\s+)?(?:اخیر|گذشته|پیش)")
RANGE = (rf"(?:از\s.+?|امروز|دیروز|این[\s\u200c]?هفته|هفته(?:\u0654|[\s\u200c]?ی)?\s*(?:گذشته|اخیر|پیش)"
         rf"|\d{{1,3}}\s+(?:روز|ساعت)[\s\u200c]*(?:ی\s+)?(?:اخیر|گذشته|پیش))")


def span(text, now) -> tuple:
    """(شروع، پایان). خالی یا ناشناخته: ۲۴ ساعت گذشته."""
    plain = " ".join((text or "").translate(NUMBERS).split())
    midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
    if found := RECENT.search(plain):
        unit = "hours" if found[2] == "ساعت" else "days"
        return now - timedelta(**{unit: int(found[1])}), now
    days = [day_of(m, now.date(), past=True) for m in ONE.finditer(plain)]
    days = [midnight.replace(year=d.year, month=d.month, day=d.day) for d in days if d]
    if days:
        end = min(days[1] + timedelta(days=1), now) if len(days) > 1 else now
        return days[0], end
    if "دیروز" in plain:
        start = midnight - timedelta(days=1)
        return start, now if plain.startswith("از") else midnight
    if "امروز" in plain:
        return midnight, now
    if re.search(r"این[\s\u200c]?هفته", plain):
        return midnight - timedelta(days=(now.weekday() - 5) % 7), now
    if "هفته" in plain:
        return now - timedelta(days=7), now
    return now - timedelta(days=1), now


# --- تکرار: "d:N" هر N روز، "h:N" هر N ساعت، "m:D" روز D هر ماه شمسی
EVERY = re.compile(rf"(?<!\w)(?:هر\s*(?P<n>\d{{1,3}})?\s*(?P<unit>روز|ساعت|هفته|ماه)(?!\w)"
                   rf"(?:\s+(?P<weekday>{WEEKDAY})(?:\u0654)?(?!\w))?"
                   rf"(?:\s+(?:روز\s+)?(?P<dom>\d{{1,2}})(?:[\s\u200c]?ا?م)?(?!\w)(?![:/]))?"
                   rf"|هر\s+(?P<day>{WEEKDAY})(?:\u0654|[\s\u200c]?ها)?(?!\w)|(?P<daily>روزانه)(?!\w))")
CLOCK = re.compile(r"(?:(?<!\w)(صبح|ظهر|عصر|شب)\s+)?(?<!\w)ساعت\s*(\d{1,2})(?::(\d\d))?"
                   r"(?:\s*(صبح|ظهر|عصر|شب|بعد[\s\u200c]?از[\s\u200c]?ظهر)(?!\w))?")


def _weekday(word) -> int:
    return next(w for _, p, w in WEEKDAYS if re.fullmatch(p, word))


def _month_day(value, day):
    """روز day از ماه شمسیِ value؛ اگر آن ماه کوتاه‌تر است، آخرین روزش."""
    year, month, _ = to_jalali(value)
    while not (found := from_jalali(year, month, day)):
        day -= 1
    return value.replace(year=found.year, month=found.month, day=found.day)


def advance(spec, due, after):
    """نوبت بعدی پس از after (نوبت‌های جاافتاده تکرار نمی‌شوند)."""
    kind, number = spec.split(":")
    number = int(number)
    while due <= after:
        if kind == "m":
            year, month, _ = to_jalali(due)
            following = from_jalali(year + month // 12, month % 12 + 1, 1)
            due = _month_day(due.replace(year=following.year, month=following.month, day=following.day), number)
        else:
            due += timedelta(hours=number) if kind == "h" else timedelta(days=number)
    return due


def repeat(text, now):
    """(spec، اولین نوبت، متن بدون عبارت زمان) یا None."""
    plain = text.translate(NUMBERS)  # طول متن ثابت می‌ماند
    every = EVERY.search(plain)
    if not every:
        return None
    unit, count = every["unit"], int(every["n"] or 1)
    word = every["weekday"] or every["day"]
    clock = CLOCK.search(plain)
    hour, minute, part = DEFAULT_HOUR, 0, ""
    if clock:
        hour, minute, part = int(clock[2]), int(clock[3] or 0), clock[4] or clock[1] or ""
        if part and part != "صبح" and hour < 12 and not (part == "ظهر" and hour >= 10):
            hour += 12
    if count < 1 or hour > 23 or minute > 59 or (unit == "ماه" and count != 1):
        return None
    due = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if unit == "ساعت":
        spec, due = f"h:{count}", now + timedelta(hours=count)
    elif unit == "ماه":
        day = int(every["dom"] or to_jalali(now.date())[2])
        if not 1 <= day <= 31:
            return None
        spec = f"m:{day}"
        due = _month_day(due, day)
    else:
        spec = f"d:{count * 7 if unit == 'هفته' or every['day'] else count}"
        if word:
            due += timedelta(days=(_weekday(word) - due.weekday()) % 7)
    if due <= now:
        due = advance(spec, due, now)
    spans = [every.span()] + ([clock.span()] if clock else [])
    rest = "".join(c for i, c in enumerate(text) if not any(a <= i < b for a, b in spans))
    return spec, due, " ".join(rest.split())


def repeat_label(spec) -> str:
    kind, number = spec.split(":")
    if kind == "m":
        return f"هر ماه، روز {number}"
    if kind == "h":
        return f"هر {number} ساعت"
    return "هر روز" if number == "1" else "هر هفته" if number == "7" else f"هر {number} روز"
