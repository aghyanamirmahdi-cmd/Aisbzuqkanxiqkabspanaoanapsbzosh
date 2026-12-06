import os

from app.botlink.protocol import ConfigError, clean_secret, clean_url


class Settings:
    """همه تنظیمات از Environment خوانده می‌شود؛ هیچ مقدار پیش‌فرض محرمانه‌ای وجود ندارد."""

    def __init__(self) -> None:
        g = os.environ.get
        self.config_errors: list[str] = []  # خطاهای قابل‌نمایش در پنل مالک (بدون افشای مقدار)
        self.env = g("APP_ENV", "development")
        self.secret_key = g("SECRET_KEY", "")
        self.data_dir = g("DATA_DIR", "./data")
        # بدون DATABASE_URL: فایل SQLite محلی (روی Render رایگان با هر Restart/Deploy پاک می‌شود)
        self.database_url = g("DATABASE_URL", "") or "sqlite+pysqlite:///" + os.path.abspath(os.path.join(self.data_dir, "app.db"))
        self.owner_email = (g("OWNER_EMAIL", "") or "").strip().lower()
        self.owner_password = g("OWNER_PASSWORD", "")
        self.run_migrations = g("RUN_MIGRATIONS", "0").lower() in ("1", "true", "yes")
        self.storage_backend = g("STORAGE_BACKEND", "local")
        self.files_dir = g("FILES_DIR", "./data/files")
        self.max_upload_mb = int(g("MAX_UPLOAD_MB", "25"))
        self.user_quota_mb = int(g("USER_QUOTA_MB", "200"))
        self.s3_bucket = g("S3_BUCKET", "")
        self.s3_endpoint = g("S3_ENDPOINT_URL", "") or None
        self.s3_region = g("S3_REGION", "auto")
        self.s3_key = g("S3_ACCESS_KEY_ID", "")
        self.s3_secret = g("S3_SECRET_ACCESS_KEY", "")
        self.telegram_bot_token = clean_secret(g("TELEGRAM_BOT_TOKEN", ""))
        self.telegram_storage_chat_id = g("TELEGRAM_STORAGE_CHAT_ID", "")
        self.telegram_storage_enabled = g("TELEGRAM_STORAGE_ENABLED", "false").lower() in ("1", "true", "yes")
        self.telegram_api_base_url = g("TELEGRAM_API_BASE_URL", "https://api.telegram.org")
        self.payment_provider = g("PAYMENT_PROVIDER", "none")
        # ── اتصال دوطرفهٔ سایت ↔ ربات (keep-alive) ──
        # مقدارها پاک‌سازی می‌شوند: فاصله/خط جدید/گیومهٔ اضافه (کپی از پنل هاست) و نبودن http(s):// باعث می‌شد
        # بدون هیچ پیام خطایی همهٔ درخواست‌ها ۴۰۱ شوند یا اصلاً ارسال نشوند.
        self.bot_link_enabled = clean_secret(g("BOT_LINK_ENABLED", "true")).lower() in ("1", "true", "yes")
        self.bot_link_secret = clean_secret(g("BOT_LINK_SECRET", ""))
        self.bot_public_url = self._url("BOT_PUBLIC_URL")
        # آدرس عمومی خود سایت؛ روی Render مقدار RENDER_EXTERNAL_URL خودکار ست می‌شود
        self.public_base_url = self._url("PUBLIC_BASE_URL") or self._url("RENDER_EXTERNAL_URL")
        try:
            self.bot_link_interval = max(60, int(clean_secret(g("BOT_LINK_INTERVAL_SECONDS", "240"))))
        except ValueError:
            self.bot_link_interval = 240
            self.config_errors.append("BOT_LINK_INTERVAL_SECONDS عدد نیست؛ مقدار پیش‌فرض ۲۴۰ استفاده شد")

    def _url(self, name: str) -> str:
        try:
            return clean_url(os.environ.get(name, ""), name)
        except ConfigError as exc:
            self.config_errors.append(str(exc))
            return ""

    @property
    def is_prod(self) -> bool:
        return self.env == "production"

    def validate(self) -> None:
        if len(self.secret_key) < 32:
            raise RuntimeError("SECRET_KEY must be set (>= 32 chars).")
        if self.database_url.startswith("sqlite") and ":memory:" not in self.database_url and not self.database_url.endswith("://"):
            os.makedirs(self.data_dir, exist_ok=True)


def get_settings() -> Settings:
    return Settings()
