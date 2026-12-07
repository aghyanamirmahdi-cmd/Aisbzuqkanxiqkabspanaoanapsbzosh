"""منطق خالص (بدون وابستگی به دیتابیس/شبکه): کدگذاری مقدارها، کپشن پیام تلگرام، تقسیم به بخش‌ها."""
from __future__ import annotations

import base64
import datetime as dt
import decimal
import enum
import json
import math
import uuid

INLINE_BLOB_MAX = 2048          # بایت؛ بزرگ‌تر از این به‌صورت عضو جدا در zip ذخیره می‌شود
CAPTION_MARK = "PBK1"           # نشانهٔ شناسایی پیام‌های بک‌آپ (پین‌شدهٔ دیگر نادیده گرفته می‌شود)
CAPTION_LIMIT = 1024            # سقف کپشن در Telegram


def encode_value(v, *, is_json: bool = False, blob_sink=None):
    """مقدار پایتون ← مقدار JSON-پذیر. نوع‌های خاص با برچسب یک‌کلیدی «$x» ذخیره می‌شوند."""
    if is_json:                              # ستون JSON همیشه بسته‌بندی می‌شود تا با برچسب‌ها اشتباه نشود
        return {"$j": v} if v is not None else None
    if v is None or isinstance(v, (bool, int, str)):
        return v
    if isinstance(v, float):
        return v if math.isfinite(v) else {"$f": repr(v)}
    if isinstance(v, (bytes, bytearray, memoryview)):
        data = bytes(v)
        if blob_sink is None or len(data) <= INLINE_BLOB_MAX:
            return {"$b64": base64.b64encode(data).decode("ascii")}
        return {"$blob": blob_sink(data)}
    if isinstance(v, dt.datetime):
        return {"$dt": v.isoformat()}
    if isinstance(v, dt.date):
        return {"$d": v.isoformat()}
    if isinstance(v, dt.time):
        return {"$t": v.isoformat()}
    if isinstance(v, dt.timedelta):
        return {"$td": v.total_seconds()}
    if isinstance(v, decimal.Decimal):
        return {"$n": str(v)}
    if isinstance(v, uuid.UUID):
        return {"$u": str(v)}
    if isinstance(v, enum.Enum):
        return encode_value(v.value)
    if isinstance(v, (dict, list, tuple)):  # ستون JSON که تشخیص داده نشد
        return {"$j": v}
    return str(v)


def decode_value(v, blob_reader=None):
    if not isinstance(v, dict) or len(v) != 1:
        return v
    (k, x), = v.items()
    if k == "$j":
        return x
    if k == "$b64":
        return base64.b64decode(x)
    if k == "$blob":
        if blob_reader is None:
            raise ValueError("blob reader required")
        return blob_reader(x)
    if k == "$dt":
        return dt.datetime.fromisoformat(x)
    if k == "$d":
        return dt.date.fromisoformat(x)
    if k == "$t":
        return dt.time.fromisoformat(x)
    if k == "$td":
        return dt.timedelta(seconds=x)
    if k == "$n":
        return decimal.Decimal(x)
    if k == "$u":
        return uuid.UUID(x)
    if k == "$f":
        return float(x)
    return v


def human_size(n: int) -> str:
    f = float(n)
    for unit in ("B", "KB", "MB", "GB"):
        if f < 1024 or unit == "GB":
            return f"{f:.0f} {unit}" if unit == "B" else f"{f:.1f} {unit}"
        f /= 1024
    return f"{n} B"


def make_caption(human: str, meta: dict) -> str:
    body = f"{CAPTION_MARK} " + json.dumps(meta, separators=(",", ":"), sort_keys=True)
    text = f"{human}\n{body}"
    if len(text) > CAPTION_LIMIT:
        raise ValueError("caption too long")
    return text


def parse_caption(text: str | None) -> dict | None:
    """متای بک‌آپ را از کپشن می‌خواند؛ هر چیزی غیر از پیام بک‌آپ معتبر → None."""
    for line in (text or "").splitlines():
        if line.startswith(CAPTION_MARK + " "):
            try:
                meta = json.loads(line[len(CAPTION_MARK) + 1:])
            except ValueError:
                return None
            if not isinstance(meta, dict) or not isinstance(meta.get("n"), int) or not isinstance(meta.get("p"), int):
                return None
            earlier = meta.get("m", [])
            if meta["p"] != meta["n"] or not isinstance(earlier, list) or len(earlier) != meta["n"] - 1:
                return None   # فقط «آخرین بخش» پین می‌شود و فهرست بخش‌های قبلی را دارد
            if not all(isinstance(i, int) for i in earlier) or not isinstance(meta.get("sha"), str):
                return None
            return meta
    return None


def part_count(total: int, part_bytes: int) -> int:
    return max(1, -(-total // part_bytes))
