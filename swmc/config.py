"""تنظیمات از متغیرهای محیطی. هیچ رازی داخل کد نیست."""
import os
import re
from dataclasses import dataclass, field

CHAT_KEYS = ("ARCHIVE_PRIMARY_CHAT_ID", "ARCHIVE_BACKUP_CHAT_ID", "BACKUP_CHAT_ID")


class ConfigError(ValueError):
    pass


@dataclass(frozen=True)
class Config:
    bot_token: str = field(repr=False)
    admin_ids: frozenset
    db_path: str
    chats: dict  # کلید -> آیدی، یا None اگر هنوز تنظیم نشده
    api_id: int = None
    api_hash: str = field(default="", repr=False)
    session_path: str = "data/archive.session"
    backup_interval_min: int = 1
    ai_key: str = field(default="", repr=False)
    ai_model: str = "gpt-5-nano"
    ai_url: str = "https://api.gapgpt.ir/v1"
    session_string: str = field(default="", repr=False)
    free_daily_limit: int = 0  # ۰ = بدون سقف
    payment_note: str = ""  # راهنمای واریز که مالک می‌نویسد
    phone: str = field(default="", repr=False)  # برای /login
    password: str = field(default="", repr=False)
    owner_id: int = 0


def load(env=None) -> Config:
    env = os.environ if env is None else env
    token = env.get("BOT_TOKEN", "").strip()
    if not re.fullmatch(r"[0-9]+:[A-Za-z0-9_-]+", token):
        raise ConfigError("BOT_TOKEN تنظیم نشده یا قالب آن نادرست است")
    admins = [x for x in re.split(r"[,\s]+", env.get("ADMIN_IDS", "")) if x]
    if not admins or not all(re.fullmatch(r"[0-9]+", x) for x in admins):
        raise ConfigError("ADMIN_IDS باید دست‌کم یک آیدی عددی داشته باشد")
    chats = {}
    for key in CHAT_KEYS:
        raw = env.get(key, "").strip()
        if raw and not re.fullmatch(r"-100[0-9]+", raw):
            raise ConfigError(f"{key} باید آیدی سوپرگروه یا کانال باشد (شروع با -100)")
        chats[key] = int(raw) if raw else None
    used = [v for v in chats.values() if v]
    if len(used) != len(set(used)):
        raise ConfigError("سه گروه آرشیو اصلی، آرشیو پشتیبان و بکاپ باید جدا باشند")
    api_id = env.get("API_ID", "").strip()
    api_hash = env.get("API_HASH", "").strip()
    if bool(api_id) != bool(api_hash):
        raise ConfigError("API_ID و API_HASH باید با هم تنظیم شوند")
    if api_id and not (re.fullmatch(r"[0-9]+", api_id) and re.fullmatch(r"[0-9a-f]{32}", api_hash)):
        raise ConfigError("قالب API_ID یا API_HASH نادرست است")
    interval = env.get("BACKUP_INTERVAL_MIN", "").strip() or "1"
    if not re.fullmatch(r"[0-9]+", interval) or int(interval) < 1:
        raise ConfigError("BACKUP_INTERVAL_MIN باید عددی دست‌کم ۱ باشد")
    limit = env.get("FREE_DAILY_LIMIT", "").strip() or "0"
    if not re.fullmatch(r"[0-9]{1,4}", limit):
        raise ConfigError("FREE_DAILY_LIMIT باید عدد باشد")
    phone = env.get("ARCHIVE_PHONE", "").replace(" ", "")
    if phone and not re.fullmatch(r"\+[0-9]{8,15}", phone):
        raise ConfigError("ARCHIVE_PHONE باید با + و کد کشور باشد")
    return Config(token, frozenset(map(int, admins)), env.get("DB_PATH", "data/swmc.db"), chats,
                  int(api_id) if api_id else None, api_hash,
                  env.get("SESSION_PATH", "data/archive.session"), int(interval),
                  env.get("GAPGPT_API_KEY", "").strip(),
                  env.get("AI_MODEL", "").strip() or "gpt-5-nano",
                  session_string=env.get("SESSION_STRING", "").strip(), free_daily_limit=int(limit),
                  payment_note=env.get("PAYMENT_NOTE", "").strip()[:500],
                  phone=phone, password=env.get("ARCHIVE_2FA_PASSWORD", ""),
                  ai_url=env.get("AI_BASE_URL", "").strip() or "https://api.gapgpt.ir/v1",
                  owner_id=int(env.get("OWNER_ID", "").strip() or 0))
