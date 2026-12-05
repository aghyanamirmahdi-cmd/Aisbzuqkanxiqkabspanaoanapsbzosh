import os


class Settings:
    """همه تنظیمات از Environment خوانده می‌شود؛ هیچ مقدار پیش‌فرض محرمانه‌ای وجود ندارد."""

    def __init__(self) -> None:
        g = os.environ.get
        self.env = g("APP_ENV", "development")
        self.secret_key = g("SECRET_KEY", "")
        self.database_url = g("DATABASE_URL", "")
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
        self.payment_provider = g("PAYMENT_PROVIDER", "none")

    @property
    def is_prod(self) -> bool:
        return self.env == "production"

    def validate(self) -> None:
        if len(self.secret_key) < 32:
            raise RuntimeError("SECRET_KEY must be set (>= 32 chars).")
        if not self.database_url:
            raise RuntimeError("DATABASE_URL must be set.")


def get_settings() -> Settings:
    return Settings()
