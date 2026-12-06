"""تنظیمات عمومی StudySpace؛ در Module.settings (JSON) ذخیره می‌شود و با پیش‌فرض‌های امن ادغام می‌شود."""
DEFAULTS = {
    "public_rooms_enabled": True,
    "user_can_create_rooms": True,
    "max_rooms_per_user": 5,
    "max_members_cap": 50,
    "default_max_members": 10,
    "upload_quota_mb": 100,
    "max_file_mb": 25,
    "allow_html_upload": False,         # HTML فقط با تأیید ادمین/فعال‌سازی
    "inactive_room_days": 14,
    "chat_enabled": True,
    "chat_rate_per_min": 20,
    "chat_max_len": 1000,
    "report_policy": "review",          # review | auto_hide
    "peek_enabled": True,               # «نگاه زنده» به تست HTML (فقط با رضایت خود عضو)
    "guests_enabled": False,            # در نسخه‌ی ۱ پیاده‌سازی نمی‌شود
}
_INT_RANGES = {"max_rooms_per_user": (0, 100), "max_members_cap": (2, 500), "default_max_members": (2, 500),
               "upload_quota_mb": (0, 10240), "max_file_mb": (1, 200), "inactive_room_days": (1, 365),
               "chat_rate_per_min": (1, 120), "chat_max_len": (50, 4000)}


def effective(module_settings: dict | None) -> dict:
    s = dict(DEFAULTS)
    for k, v in (module_settings or {}).get("study_space", module_settings or {}).items():
        if k in DEFAULTS and type(v) is type(DEFAULTS[k]):
            s[k] = v
    return s


def validate_patch(patch: dict) -> dict:
    """فقط کلیدهای شناخته‌شده با نوع و بازه‌ی درست؛ در غیر این صورت ValueError."""
    out = {}
    for k, v in patch.items():
        if k not in DEFAULTS:
            raise ValueError(f"unknown setting: {k}")
        if type(v) is not type(DEFAULTS[k]):
            raise ValueError(f"bad type: {k}")
        if k in _INT_RANGES and not (_INT_RANGES[k][0] <= v <= _INT_RANGES[k][1]):
            raise ValueError(f"out of range: {k}")
        if k == "report_policy" and v not in ("review", "auto_hide"):
            raise ValueError("bad report_policy")
        out[k] = v
    return out
