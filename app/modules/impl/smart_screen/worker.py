"""Worker SMART SCREEN: `python -m app.modules.impl.smart_screen.worker`

- اتصال مستقیم به همان دیتابیس وب (DATABASE_URL از Environment؛ secret در کد/لاگ نیست). هیچ endpoint عمومی بدون احراز هویت وجود ندارد.
- مدل فقط اینجا و به‌صورت lazy از Hugging Face دانلود می‌شود (cache: SMART_SCREEN_MODEL_CACHE_DIR / HF_HOME).
- حالت embedded (SMART_SCREEN_WORKER_ENABLED=1 در پردازش وب): فقط jobهای import و lexical_only؛ هرگز مدل بارگذاری نمی‌کند."""
import argparse
import logging
import os
import signal
import socket
import threading
import uuid

from .config import load_config
from .jobs import WorkerContext, process_one

log = logging.getLogger("smart_screen.worker")


def make_context(mode: str = "standalone", allow_models: bool = True) -> WorkerContext:
    cfg = load_config()
    wid = f"{mode}-{socket.gethostname()[:30]}-{uuid.uuid4().hex[:8]}"
    return WorkerContext(worker_id=wid, cfg=cfg, mode=mode, allow_models=allow_models, hostname=socket.gethostname())


def run_loop(ctx: WorkerContext, stop: threading.Event, once: bool = False) -> None:
    log.info("worker %s started (mode=%s models=%s)", ctx.worker_id, ctx.mode, ctx.allow_models)
    while not stop.is_set():
        try:
            did = process_one(ctx)
        except Exception:      # خطای زیرساخت (مثلاً قطع DB): کمی صبر و ادامه
            log.exception("worker iteration failed")
            did = False
            stop.wait(min(30, ctx.cfg.worker_poll_seconds * 3))
        if once:
            return
        if not did:
            stop.wait(ctx.cfg.worker_poll_seconds)


def start_embedded() -> tuple[threading.Thread, threading.Event]:
    """thread سبک داخل پردازش وب (Render رایگان): فقط import و lexical_only."""
    ctx = make_context("embedded", allow_models=False)
    stop = threading.Event()
    t = threading.Thread(target=run_loop, args=(ctx, stop), name="smart-screen-embedded", daemon=True)
    t.start()
    return t, stop


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="SMART SCREEN inference worker")
    ap.add_argument("--once", action="store_true", help="یک دور پردازش و خروج")
    ap.add_argument("--no-models", action="store_true", help="فقط import و lexical_only")
    ap.add_argument("--warmup", action="store_true", help="مدل پیش‌فرض را پیش از شروع بارگذاری کن (دانلود/گرم‌کردن)")
    a = ap.parse_args(argv)
    logging.basicConfig(level=os.environ.get("LOG_LEVEL", "INFO"), format="%(asctime)s %(levelname)s %(name)s %(message)s")
    from app import models_registry  # noqa: F401
    from app.core import db as dbm
    from app.core.config import get_settings
    dbm.init_engine(get_settings().database_url)
    ctx = make_context("standalone", allow_models=not a.no_models)
    if a.warmup and ctx.allow_models and ctx.cfg.model_backend in ("e5_local", "specter2_local"):
        from .jobs import _get_manager
        mm = _get_manager(ctx, ctx.cfg.model_backend, ctx.cfg.embedding_model)
        mm.ensure_loaded()
        log.info("model ready: %s", mm.info())
    stop = threading.Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: stop.set())
    run_loop(ctx, stop, once=a.once)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
