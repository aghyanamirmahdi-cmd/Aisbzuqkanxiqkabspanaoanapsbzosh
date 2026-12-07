"""زمان‌بندی و هماهنگی بک‌آپ تلگرام.

چرخهٔ هر ۱ دقیقه (BACKUP_INTERVAL_SECONDS):
  ۱) اگر هنوز «بررسی پین» انجام نشده (دیتابیس تازه/خالی) → اول پیام پین‌شدهٔ گروه بررسی و با داده‌های فعلی ادغام می‌شود؛
     تا این بررسی موفق نشود هیچ بک‌آپ جدیدی ارسال/پین نمی‌شود (تا بک‌آپ سالم قدیمی با یک بک‌آپ خالی جایگزین نشود).
  ۲) زیپ کامل ساخته می‌شود (بیش از ~۱۸MB → چند بخش، چون ربات‌ها فقط تا ۲۰MB دانلود می‌کنند).
  ۳) در گروه ارسال، آخرین بخش پین، و پین بک‌آپ قبلی برداشته می‌شود.
"""
from __future__ import annotations

import hashlib
import logging
import os
import re
import shutil
import tempfile
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone

from app.backup import codec
from app.backup.telegram import BackupTelegram, BackupTelegramError
from app.core import db as dbm
from app.core.config import get_settings
from app.core.models import Setting

log = logging.getLogger("backup")
STATE_KEY = "backup_state"
HISTORY_CAP = 500

_state_lock = threading.Lock()
_run_lock = threading.Lock()
_restore_done = False


# ───────────── پیکربندی ─────────────
@dataclass
class BackupConfig:
    enabled: bool
    token: str
    chat_id: str
    api_base: str
    interval: int
    part_bytes: int
    max_total_bytes: int
    keep_last: int
    skip_unchanged: bool
    files_dir: str
    storage_backend: str
    problems: list[str] = field(default_factory=list)

    @property
    def ready(self) -> bool:
        return self.enabled and not self.problems


def load_config() -> BackupConfig:
    s = get_settings()
    token = (s.telegram_bot_token or "").strip()
    chat = (s.backup_chat_id or "").strip()
    base = (s.telegram_api_base_url or "https://api.telegram.org").rstrip("/")
    problems: list[str] = []
    if not re.fullmatch(r"\d+:[A-Za-z0-9_-]+", token):
        problems.append("TELEGRAM_BOT_TOKEN تنظیم نشده یا نامعتبر است")
    if not chat or len(chat) > 128:
        problems.append("شناسهٔ گروه (TELEGRAM_STORAGE_CHAT_ID یا BACKUP_TELEGRAM_CHAT_ID) تنظیم نشده است")
    if not base.startswith("https://") and not (s.env == "test" and base.startswith("http://")):
        problems.append("TELEGRAM_API_BASE_URL باید https باشد")
    return BackupConfig(enabled=s.backup_enabled, token=token, chat_id=chat, api_base=base, interval=s.backup_interval,
                        part_bytes=s.backup_part_mb * 1024 * 1024, max_total_bytes=s.backup_max_total_mb * 1024 * 1024,
                        keep_last=s.backup_keep_last, skip_unchanged=s.backup_skip_unchanged,
                        files_dir=s.files_dir if os.path.isdir(s.files_dir) else "",
                        storage_backend=s.storage_backend, problems=problems)


def _client(cfg: BackupConfig) -> BackupTelegram:       # در تست جایگزین می‌شود
    return BackupTelegram(cfg.token, cfg.chat_id, cfg.api_base)


# ───────────── وضعیت (جدول settings) ─────────────
def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def load_state() -> dict:
    try:
        db = dbm.SessionLocal()
        try:
            row = db.get(Setting, STATE_KEY)
            return dict((row.value or {}).get("v") or {}) if row else {}
        finally:
            db.close()
    except Exception as exc:  # noqa: BLE001
        log.warning("backup state could not be read (%s)", type(exc).__name__)
        return {}


def save_state(patch: dict) -> dict:
    with _state_lock:
        try:
            db = dbm.SessionLocal()
            try:
                row = db.get(Setting, STATE_KEY) or Setting(key=STATE_KEY, value={"v": {}})
                st = dict((row.value or {}).get("v") or {})
                st.update(patch)
                row.value = {"v": st}
                db.add(row)
                db.commit()
                return st
            finally:
                db.close()
        except Exception as exc:  # noqa: BLE001
            log.warning("backup state could not be saved (%s)", type(exc).__name__)
            return dict(patch)


def _record_error(code: str, message: str = "") -> None:
    save_state({"last_error": {"code": code, "message": message[:300]}, "last_error_at": _now()})


# ───────────── پین‌شده ← دانلود ← ادغام ─────────────
def find_pinned(tg) -> dict | None:
    """پیام پین‌شدهٔ گروه، فقط اگر واقعاً بک‌آپِ این برنامه باشد (کپشن PBK1)؛ هر پین دیگری نادیده گرفته می‌شود."""
    pm = tg.get_chat().get("pinned_message")
    if not isinstance(pm, dict):
        return None
    doc, meta = pm.get("document"), codec.parse_caption(pm.get("caption"))
    if not isinstance(doc, dict) or not doc.get("file_id") or not meta:
        return None
    return {"message_id": pm["message_id"], "file_id": doc["file_id"], "meta": meta}


def download_pinned(tg, pinned: dict, dest: str, part_limit: int = 20 * 1024 * 1024) -> str:
    meta = pinned["meta"]
    digest = hashlib.sha256()
    with open(dest, "wb") as out:
        class _Tee:                                   # هش کل فایل هنگام نوشتن
            def write(self, b):
                digest.update(b)
                return out.write(b)

        for mid in meta.get("m", []):                  # بخش‌های قبلی: فوروارد موقت → file_id → حذف نسخهٔ فوروارد
            fwd = tg.forward(mid)
            try:
                tg.download(fwd["file_id"], _Tee(), part_limit)
            finally:
                try:
                    tg.delete(fwd["message_id"])
                except BackupTelegramError:
                    log.warning("temporary forwarded message %s could not be deleted", fwd["message_id"])
        tg.download(pinned["file_id"], _Tee(), part_limit)
    if digest.hexdigest() != meta["sha"]:
        raise BackupTelegramError("downloaded backup failed SHA-256 verification", "checksum_mismatch")
    return dest


def restore_from_pin(force: bool = False) -> dict:
    """پیام پین‌شده را (اگر بک‌آپ باشد) با داده‌های فعلی ادغام می‌کند. ردیف‌های موجود بازنویسی نمی‌شوند."""
    global _restore_done
    from app.backup import restore as restore_mod
    cfg = load_config()
    if not cfg.ready:
        return {"status": "not_configured", "problems": cfg.problems}
    tg = _client(cfg)
    pinned = find_pinned(tg)
    if not pinned:
        save_state({"restore_checked_at": _now()})
        _restore_done = True
        return {"status": "no_pinned_backup"}
    tmpdir = tempfile.mkdtemp(prefix="pbk-restore-")
    try:
        path = download_pinned(tg, pinned, os.path.join(tmpdir, "pinned.zip"))
        report = restore_mod.merge_archive(path, files_dir=cfg.files_dir or get_settings().files_dir)
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)
    summary = {"backup_id": report["backup_id"], "created_at": report["created_at"], "at": _now(),
               "rows_inserted": report["rows_inserted"], "rows_failed": report["rows_failed"],
               "files": report.get("files") or {}}
    save_state({"restore_checked_at": _now(), "restored": summary})
    _restore_done = True
    log.warning("backup merged from pinned message: %s rows inserted, %s failed",
                report["rows_inserted"], report["rows_failed"])
    return {"status": "restored", **summary, "tables": report["tables"], "unknown_tables": report["unknown_tables"]}


def startup_restore() -> dict:
    """هنگام بالا آمدن (قبل از seed/ساخت مالک) صدا زده می‌شود. اگر این دیتابیس قبلاً بک‌آپ/بررسی داشته، کاری نمی‌کند."""
    global _restore_done
    _restore_done = False
    cfg = load_config()
    if not cfg.ready:
        _restore_done = True
        return {"status": "disabled" if not cfg.enabled else "not_configured"}
    st = load_state()
    if st.get("last_backup") or st.get("restore_checked_at"):
        _restore_done = True
        return {"status": "skipped_state_present"}
    try:
        return restore_from_pin()
    except Exception as exc:  # noqa: BLE001  حلقهٔ بک‌آپ تا موفقیت این مرحله هیچ چیز ارسال/پین نمی‌کند
        code = getattr(exc, "code", type(exc).__name__)
        log.error("startup restore check failed (%s); backups are held until it succeeds", code)
        return {"status": "error", "error": code}


# ───────────── یک نوبت بک‌آپ ─────────────
def _fmt(ts: str) -> str:
    return ts.replace("T", " ").replace("+00:00", " UTC")


def run_backup_once(reason: str = "schedule") -> dict:
    from app.backup import archive
    global _restore_done
    cfg = load_config()
    if not cfg.ready:
        return {"ok": False, "skipped": "not_configured", "problems": cfg.problems}
    if not _run_lock.acquire(blocking=False):
        return {"ok": False, "skipped": "busy"}
    tmpdir = tempfile.mkdtemp(prefix="pbk-")
    sent: list[dict] = []
    tg = None
    try:
        tg = _client(cfg)
        if not _restore_done:
            r = restore_from_pin()
            if r.get("status") == "not_configured":
                return {"ok": False, "skipped": "not_configured"}
        zip_path = os.path.join(tmpdir, "backup.zip")
        manifest = archive.build_archive(zip_path, files_dir=cfg.files_dir, storage_backend=cfg.storage_backend)
        st = load_state()
        if cfg.skip_unchanged and reason == "schedule" and st.get("content_sha") == manifest["content_sha256"]:
            save_state({"last_check_at": _now(), "last_skip": "unchanged"})
            return {"ok": True, "skipped": "unchanged"}
        total = os.path.getsize(zip_path)
        if total > cfg.max_total_bytes:
            _record_error("too_large", f"{codec.human_size(total)} > {codec.human_size(cfg.max_total_bytes)}")
            return {"ok": False, "error": "too_large", "size": total}
        sha = hashlib.sha256()
        with open(zip_path, "rb") as f:
            for chunk in iter(lambda: f.read(1024 * 1024), b""):
                sha.update(chunk)
        n = codec.part_count(total, cfg.part_bytes)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
        base = f"platform-backup-{stamp}.zip"
        rows = sum(t["rows"] for t in manifest["tables"].values())
        with open(zip_path, "rb") as f:
            for i in range(1, n + 1):
                data = f.read(cfg.part_bytes)
                meta = {"id": manifest["id"], "p": i, "n": n}
                if i == n:
                    meta.update({"sha": sha.hexdigest(), "m": [s["message_id"] for s in sent], "sz": total})
                human = (f"💾 Platform backup · {_fmt(manifest['created_at'])} · {codec.human_size(total)} · "
                         f"{len(manifest['tables'])} tables · {rows} rows" + (f" · part {i}/{n}" if n > 1 else ""))
                sent.append(tg.send_document(base if n == 1 else f"{base}.{i:03d}", data, codec.make_caption(human, meta)))
        last = sent[-1]
        pin_error = None
        try:
            tg.pin(last["message_id"])
            prev = (st.get("last_backup") or {}).get("pinned_message_id")
            if prev and prev != last["message_id"]:
                try:
                    tg.unpin(prev)
                except BackupTelegramError:
                    pass
        except BackupTelegramError as exc:
            pin_error = exc.code
            log.error("backup uploaded but pinning failed (%s) — bot needs admin 'Pin messages' right", exc.code)
        ids = [s["message_id"] for s in sent]
        history = (st.get("history") or []) + [ids]
        if cfg.keep_last > 0 and len(history) > cfg.keep_last:
            for old in history[:-cfg.keep_last]:
                for mid in old:
                    try:
                        tg.delete(mid)
                    except BackupTelegramError:
                        pass
            history = history[-cfg.keep_last:]
        save_state({
            "last_backup": {"id": manifest["id"], "at": manifest["created_at"], "bytes": total, "parts": n,
                            "message_ids": ids, "pinned_message_id": last["message_id"] if not pin_error else None,
                            "tables": len(manifest["tables"]), "rows": rows, "files": manifest["files"]["count"],
                            "pin_ok": pin_error is None},
            "last_ok_at": _now(), "content_sha": manifest["content_sha256"], "history": history[-HISTORY_CAP:],
            "ok_count": int(st.get("ok_count") or 0) + 1, "last_error": None,
            "pin_error": pin_error})
        return {"ok": True, "id": manifest["id"], "bytes": total, "parts": n, "rows": rows,
                "pinned": pin_error is None, "pin_error": pin_error}
    except BackupTelegramError as exc:
        for s in sent:                                   # بخش‌های نیمه‌کاره را جمع کن
            try:
                tg.delete(s["message_id"])
            except Exception:  # noqa: BLE001
                pass
        _record_error(exc.code, str(exc))
        log.error("backup failed: %s", exc.code)
        return {"ok": False, "error": exc.code}
    except Exception as exc:  # noqa: BLE001
        _record_error(type(exc).__name__, str(exc))
        log.exception("backup failed")
        return {"ok": False, "error": type(exc).__name__}
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)
        _run_lock.release()


# ───────────── حلقهٔ پس‌زمینه ─────────────
def start_background():
    cfg = load_config()
    if not cfg.enabled:
        log.info("backup: disabled (BACKUP_ENABLED=false)")
        return None
    if cfg.problems:
        for p in cfg.problems:
            log.warning("backup: %s", p)
        return None
    stop = threading.Event()

    def loop():
        stop.wait(20)                                    # بگذار اپ کامل بالا بیاید
        while not stop.is_set():
            t0 = time.monotonic()
            try:
                run_backup_once("schedule")
            except Exception:  # noqa: BLE001
                log.exception("backup loop error")
            stop.wait(max(1.0, load_config().interval - (time.monotonic() - t0)))

    t = threading.Thread(target=loop, name="backup", daemon=True)
    t.start()
    log.info("backup loop started (every %ss → Telegram chat %s)", cfg.interval, "…" + cfg.chat_id[-4:])
    return t, stop


def final_backup(timeout: float = 20.0) -> None:
    """هنگام خاموش‌شدن (Deploy/Restart) یک بک‌آپ آخر؛ بیشینه‌تلاش و با مهلت."""
    t = threading.Thread(target=lambda: run_backup_once("shutdown"), name="backup-final", daemon=True)
    t.start()
    t.join(timeout)


# ───────────── وضعیت برای پنل مالک ─────────────
def describe(cfg: BackupConfig, st: dict) -> dict:
    def age(key):
        v = st.get(key)
        try:
            return int((datetime.now(timezone.utc) - datetime.fromisoformat(v)).total_seconds()) if v else None
        except ValueError:
            return None

    hints = []
    if not cfg.enabled:
        hints.append({"level": "warn", "text": "بک‌آپ با BACKUP_ENABLED=false خاموش است"})
    for p in cfg.problems:
        hints.append({"level": "error", "text": p})
    err = (st.get("last_error") or {}).get("code")
    if st.get("pin_error") == "no_admin_rights" or err == "no_admin_rights":
        hints.append({"level": "error", "text": "ربات در گروه ادمین نیست یا اجازهٔ «Pin messages» ندارد؛ بدون پین، بازیابی خودکار کار نمی‌کند"})
    if err == "chat_not_found":
        hints.append({"level": "error", "text": "گروه پیدا نشد؛ شناسهٔ گروه را بررسی کنید و ربات را به گروه اضافه کنید"})
    if err == "too_large":
        hints.append({"level": "error", "text": "حجم بک‌آپ از BACKUP_MAX_TOTAL_MB بیشتر است"})
    if cfg.ready and not (st.get("last_backup") or {}).get("pin_ok", True):
        hints.append({"level": "warn", "text": "آخرین بک‌آپ ارسال شد ولی پین نشد"})
    lb = st.get("last_backup") or {}
    window = cfg.interval * 3
    last_ok = age("last_ok_at")
    return {"enabled": cfg.enabled, "configured": not cfg.problems, "chat_tail": cfg.chat_id[-4:] if cfg.chat_id else "",
            "interval_seconds": cfg.interval, "part_mb": cfg.part_bytes // (1024 * 1024),
            "keep_last": cfg.keep_last, "skip_unchanged": cfg.skip_unchanged,
            "healthy": cfg.ready and last_ok is not None and last_ok <= max(window, 180),
            "last_ok_seconds_ago": last_ok, "ok_count": st.get("ok_count", 0),
            "last_backup": {k: lb.get(k) for k in ("id", "at", "bytes", "parts", "tables", "rows", "files", "pin_ok")} if lb else None,
            "last_error": st.get("last_error"), "last_error_seconds_ago": age("last_error_at"),
            "restored": st.get("restored"), "restore_checked": bool(st.get("restore_checked_at")),
            "retained_backups": len(st.get("history") or []), "hints": hints}
