"""ساخت آرشیو zip از «همهٔ داده»: همهٔ جدول‌های دیتابیس (شامل محتوای فایل‌های db-storage) + فایل‌های دیسک محلی.

* SQLite: با API رسمی `backup` یک نمای سازگار (snapshot) از دیتابیس زنده گرفته می‌شود؛ PostgreSQL: تراکنش REPEATABLE READ.
  پس همهٔ جدول‌ها از یک لحظهٔ واحد هستند (سفارش/دفترکل ناسازگار نمی‌شوند).
* خروجی مستقل از نوع دیتابیس است (JSON Lines)؛ مقدار حجیم (فایل‌ها) به‌صورت عضو جدا در zip می‌آید.
* رازها (SECRET_KEY، توکن‌ها، DATABASE_URL، کلید Fernet) عمداً داخل آرشیو نمی‌آیند.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import shutil
import sqlite3
import tempfile
import uuid
import zipfile
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import JSON, create_engine, inspect, select
from sqlalchemy.pool import NullPool

from app import models_registry  # noqa: F401  (کامل‌شدن metadata)
from app.backup import codec
from app.core import db as dbm

log = logging.getLogger("backup")

FORMAT, VERSION = "platform-backup", 1
STATE_KEY = "backup_state"                 # وضعیت خود بک‌آپ داخل آرشیو نمی‌رود
EXCLUDED_SETTING_KEYS = frozenset({STATE_KEY})


@contextmanager
def snapshot():
    """Connection سازگار (فقط‌خواندنی عملاً) از دیتابیس."""
    engine = dbm.get_engine()
    if engine is None:
        raise RuntimeError("database engine is not initialised")
    if engine.dialect.name == "sqlite":
        tmpdir = tempfile.mkdtemp(prefix="pbk-snap-")
        path = os.path.join(tmpdir, "snapshot.db")
        raw = engine.raw_connection()
        try:
            dst = sqlite3.connect(path)
            try:
                raw.driver_connection.backup(dst)      # کپی اتمیک و سازگار حتی هنگام نوشتن همزمان
            finally:
                dst.close()
        finally:
            raw.close()
        snap_engine = create_engine(f"sqlite+pysqlite:///{path}", poolclass=NullPool)
        try:
            with snap_engine.connect() as conn:
                yield conn
        finally:
            snap_engine.dispose()
            shutil.rmtree(tmpdir, ignore_errors=True)
    else:
        with engine.connect() as conn:
            conn.execution_options(isolation_level="REPEATABLE READ")
            try:
                yield conn
            finally:
                conn.rollback()


def _dump_table(zf: zipfile.ZipFile, conn, table, tmpdir: str):
    json_cols = {c.name for c in table.columns if isinstance(c.type, JSON)}
    jsonl_hash, content_hash = hashlib.sha256(), hashlib.sha256()
    state = {"blobs": 0}

    def sink(data: bytes) -> str:
        state["blobs"] += 1
        name = f"blobs/{table.name}/{state['blobs']}.bin"
        zf.writestr(name, data)                    # هیچ handle باز دیگری وجود ندارد (JSONL موقتاً روی دیسک است)
        content_hash.update(hashlib.sha256(data).digest())
        return name

    stmt = select(table).execution_options(stream_results=True)
    if table.name == "settings":
        stmt = stmt.where(table.c.key.not_in(EXCLUDED_SETTING_KEYS))
    tmp_path = os.path.join(tmpdir, f"{table.name}.jsonl")
    rows = 0
    with open(tmp_path, "wb") as out:
        for row in conn.execute(stmt):
            m = row._mapping
            rec = [codec.encode_value(m[c], is_json=c.name in json_cols, blob_sink=sink) for c in table.columns]
            line = json.dumps(rec, separators=(",", ":"), ensure_ascii=False, default=str).encode("utf-8") + b"\n"
            out.write(line)
            jsonl_hash.update(line)
            content_hash.update(line)
            rows += 1
    member = f"tables/{table.name}.jsonl"
    zf.write(tmp_path, member)
    os.unlink(tmp_path)
    return {"rows": rows, "columns": [c.name for c in table.columns], "member": member,
            "sha256": jsonl_hash.hexdigest(), "blobs": state["blobs"]}, content_hash.digest()


def _add_files(zf: zipfile.ZipFile, root: Path, content_hash) -> dict:
    count = total = 0
    if not root.is_dir():
        return {"count": 0, "bytes": 0}
    for p in sorted(root.rglob("*")):
        try:
            if p.is_symlink() or not p.is_file() or p.name.endswith((".tmp", ".restoring")):
                continue
            st = p.stat()
            rel = p.relative_to(root).as_posix()
            zf.write(p, f"files/{rel}")
        except (FileNotFoundError, PermissionError):   # فایل هم‌زمان حذف شد/قابل‌خواندن نیست
            continue
        content_hash.update(f"{rel}|{st.st_size}|{st.st_mtime_ns}".encode())
        count += 1
        total += st.st_size
    return {"count": count, "bytes": total}


def build_archive(out_path: str, *, files_dir: str = "", storage_backend: str = "") -> dict:
    """آرشیو را در out_path می‌نویسد و manifest را برمی‌گرداند."""
    tmpdir = tempfile.mkdtemp(prefix="pbk-dump-")
    content = hashlib.sha256()
    manifest = {"format": FORMAT, "version": VERSION, "id": uuid.uuid4().hex[:12],
                "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                "storage_backend": storage_backend, "tables": {}, "files": {"count": 0, "bytes": 0}}
    try:
        with zipfile.ZipFile(out_path, "w", zipfile.ZIP_DEFLATED, compresslevel=1, allowZip64=True) as zf:
            with snapshot() as conn:
                insp = inspect(conn)
                have = set(insp.get_table_names())
                manifest["dialect"] = conn.dialect.name
                if "alembic_version" in have:
                    try:
                        manifest["alembic_version"] = conn.exec_driver_sql("SELECT version_num FROM alembic_version").scalar()
                    except Exception:  # noqa: BLE001
                        manifest["alembic_version"] = None
                for table in dbm.Base.metadata.sorted_tables:
                    if table.name not in have:
                        continue
                    info, digest = _dump_table(zf, conn, table, tmpdir)
                    manifest["tables"][table.name] = info
                    content.update(table.name.encode() + digest)
            if files_dir:
                manifest["files"] = _add_files(zf, Path(files_dir), content)
            manifest["content_sha256"] = content.hexdigest()
            zf.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=1))
    except BaseException:
        try:
            os.unlink(out_path)
        except OSError:
            pass
        raise
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)
    return manifest
