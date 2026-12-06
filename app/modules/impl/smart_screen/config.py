"""تنظیمات SMART SCREEN از Environment (بدون وابستگی به فریم‌ورک). همه پیش‌فرض‌ها کم‌مصرف و امن‌اند."""
import os
from dataclasses import dataclass

BACKENDS = ("e5_local", "specter2_local", "lexical_only", "remote_worker")
MODEL_BACKENDS = ("e5_local", "specter2_local")        # backendهایی که مدل واقعی اجرا می‌کنند
DEFAULT_E5 = "intfloat/multilingual-e5-small"
DEFAULT_SPECTER2_BASE = "allenai/specter2_base"
DEFAULT_SPECTER2_ADAPTER = "allenai/specter2"


def _b(v: str, d: bool = False) -> bool:
    return (os.environ.get(v, "1" if d else "0")).strip().lower() in ("1", "true", "yes", "on")


def _i(v: str, d: int, lo: int = 1, hi: int = 10**9) -> int:
    try:
        return max(lo, min(hi, int(os.environ.get(v, d))))
    except (TypeError, ValueError):
        return d


@dataclass(frozen=True)
class SSConfig:
    enabled: bool
    model_backend: str
    embedding_model: str
    model_cache_dir: str
    batch_size: int
    max_import_records: int
    max_file_mb: int
    user_quota_mb: int
    worker_enabled: bool            # worker جاسازی‌شده در پردازش وب (فقط jobهای import و lexical_only)
    worker_poll_seconds: int
    max_concurrent_jobs: int
    pdf_enabled: bool
    ocr_enabled: bool
    model_timeout_seconds: int
    model_load_timeout_seconds: int
    allow_fallback: bool            # پیش‌فرض: fallback خاموش؛ فقط با انتخاب آگاهانهٔ ادمین/پروژه
    stale_job_seconds: int


def load_config() -> SSConfig:
    backend = os.environ.get("SMART_SCREEN_MODEL_BACKEND", "e5_local").strip().lower()
    if backend not in BACKENDS:
        backend = "e5_local"
    return SSConfig(
        enabled=_b("SMART_SCREEN_ENABLED", True),
        model_backend=backend,
        embedding_model=os.environ.get("SMART_SCREEN_EMBEDDING_MODEL", DEFAULT_E5).strip() or DEFAULT_E5,
        model_cache_dir=os.environ.get("SMART_SCREEN_MODEL_CACHE_DIR", "") or os.environ.get("HF_HOME", "") or "./data/models",
        batch_size=_i("SMART_SCREEN_BATCH_SIZE", 16, 1, 256),
        max_import_records=_i("SMART_SCREEN_MAX_IMPORT_RECORDS", 10_000, 1, 200_000),
        max_file_mb=_i("SMART_SCREEN_MAX_FILE_MB", 10, 1, 500),
        user_quota_mb=_i("SMART_SCREEN_USER_QUOTA_MB", 100, 1, 100_000),
        worker_enabled=_b("SMART_SCREEN_WORKER_ENABLED", False),
        worker_poll_seconds=_i("SMART_SCREEN_WORKER_POLL_SECONDS", 5, 1, 3600),
        max_concurrent_jobs=_i("SMART_SCREEN_MAX_CONCURRENT_JOBS", 1, 1, 16),
        pdf_enabled=_b("SMART_SCREEN_PDF_ENABLED", False),
        ocr_enabled=_b("SMART_SCREEN_OCR_ENABLED", False),
        model_timeout_seconds=_i("SMART_SCREEN_MODEL_TIMEOUT_SECONDS", 300, 5, 7200),
        model_load_timeout_seconds=_i("SMART_SCREEN_MODEL_LOAD_TIMEOUT_SECONDS", 1800, 10, 14400),
        allow_fallback=_b("SMART_SCREEN_ALLOW_FALLBACK", False),
        stale_job_seconds=_i("SMART_SCREEN_STALE_JOB_SECONDS", 180, 10, 86400),
    )
