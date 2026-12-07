"""ادغام (merge) آرشیو بک‌آپ در دیتابیس فعلی.

قاعدهٔ ادغام: «ردیف‌های موجود دست‌نخورده می‌مانند؛ ردیف‌هایی که در دیتابیس نیستند اضافه می‌شوند.»
* با INSERT … ON CONFLICT DO NOTHING (کلید اصلی و هر قید یکتای دیگر مثل ایمیل/slug) هیچ ردیفی بازنویسی نمی‌شود.
* ردیفی که به والدِ هنوز-واردنشده وابسته است (FK) کنار گذاشته و در چند دور دوباره امتحان می‌شود.
* فایل‌های دیسک محلی فقط اگر وجود نداشته باشند نوشته می‌شوند. دنبالهٔ (sequence) شناسه‌ها در PostgreSQL اصلاح می‌شود.
"""
from __future__ import annotations

import json
import logging
import os
import shutil
import zipfile
from pathlib import Path

from sqlalchemy import Integer, func, select, text

from app.backup import archive, codec
from app.core import db as dbm

log = logging.getLogger("backup")
BATCH_ROWS, BATCH_BYTES = 500, 8 * 1024 * 1024


def _stmt(table, dialect: str):
    if dialect == "postgresql":
        from sqlalchemy.dialects.postgresql import insert
        return insert(table).on_conflict_do_nothing()
    if dialect == "sqlite":
        from sqlalchemy.dialects.sqlite import insert
        return insert(table).on_conflict_do_nothing()
    from sqlalchemy import insert
    return insert(table)


def _count(conn, table) -> int:
    return int(conn.execute(select(func.count()).select_from(table)).scalar() or 0)


def _restore_table(zf, engine, table, info, deferred, report):
    live_cols = {c.name for c in table.columns}
    use = [(i, n) for i, n in enumerate(info["columns"]) if n in live_cols]
    stats = report["tables"].setdefault(table.name, {"in_backup": info["rows"], "inserted": 0, "failed": 0})
    if not use or not info["rows"]:
        return
    stmt = _stmt(table, engine.dialect.name)
    reader = zf.read
    with engine.connect() as conn:
        before = _count(conn, table)

        def flush(batch):
            if not batch:
                return
            try:
                with conn.begin_nested():
                    conn.execute(stmt, batch)
            except Exception:  # noqa: BLE001  یک ردیف بد کل دسته را خراب نکند
                for row in batch:
                    try:
                        with conn.begin_nested():
                            conn.execute(stmt, [row])
                    except Exception as exc:  # noqa: BLE001
                        deferred.append((table, row, type(exc).__name__))

        batch, size = [], 0
        with zf.open(info["member"]) as fh:
            for raw in fh:
                rec = json.loads(raw)
                row = {}
                for i, name in use:
                    v = codec.decode_value(rec[i], reader)
                    if isinstance(v, bytes):
                        size += len(v)
                    row[name] = v
                batch.append(row)
                size += len(raw)
                if len(batch) >= BATCH_ROWS or size >= BATCH_BYTES:
                    flush(batch)
                    batch, size = [], 0
            flush(batch)
        conn.commit()
        stats["_before"] = before


def _retry_deferred(engine, deferred, report):
    for _ in range(3):
        if not deferred:
            return
        remaining, progress = [], False
        with engine.connect() as conn:
            for table, row, err in deferred:
                try:
                    with conn.begin_nested():
                        conn.execute(_stmt(table, engine.dialect.name), [row])
                    progress = True
                except Exception as exc:  # noqa: BLE001
                    remaining.append((table, row, type(exc).__name__))
            conn.commit()
        deferred[:] = remaining
        if not progress:
            return
    for table, _row, err in deferred:
        st = report["tables"][table.name]
        st["failed"] += 1
        st.setdefault("errors", {})
        st["errors"][err] = st["errors"].get(err, 0) + 1


def _fix_sequences(engine, tables):
    if engine.dialect.name != "postgresql":
        return
    q = engine.dialect.identifier_preparer.quote
    for table in tables:
        pk = list(table.primary_key.columns)
        if len(pk) != 1 or not isinstance(pk[0].type, Integer):
            continue
        t, c = q(table.name), q(pk[0].name)
        try:
            with engine.begin() as conn:
                conn.execute(text(
                    f"SELECT setval(pg_get_serial_sequence('{t}', '{pk[0].name}'), "
                    f"COALESCE((SELECT MAX({c}) FROM {t}), 1), (SELECT MAX({c}) FROM {t}) IS NOT NULL)"))
        except Exception:  # noqa: BLE001
            log.warning("could not reset sequence for %s", table.name)


def _restore_files(zf, root: Path) -> dict:
    out = {"restored": 0, "kept_existing": 0, "skipped_unsafe": 0}
    root = root.resolve()
    for info in zf.infolist():
        if not info.filename.startswith("files/") or info.is_dir():
            continue
        target = (root / info.filename[len("files/"):]).resolve()
        if root not in target.parents:               # جلوگیری از zip-slip
            out["skipped_unsafe"] += 1
            continue
        if target.exists():
            out["kept_existing"] += 1
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_name(target.name + ".restoring")
        with zf.open(info) as src, open(tmp, "wb") as dst:
            shutil.copyfileobj(src, dst)
        os.replace(tmp, target)
        out["restored"] += 1
    return out


def merge_archive(zip_path: str, *, files_dir: str = "") -> dict:
    engine = dbm.get_engine()
    report: dict = {"tables": {}, "files": {}, "unknown_tables": []}
    deferred: list = []
    with zipfile.ZipFile(zip_path) as zf:
        bad = zf.testzip()
        if bad:
            raise ValueError(f"corrupt archive member: {bad}")
        manifest = json.loads(zf.read("manifest.json"))
        if manifest.get("format") != archive.FORMAT or int(manifest.get("version", 0)) > archive.VERSION:
            raise ValueError("unsupported backup format")
        live = {t.name: t for t in dbm.Base.metadata.sorted_tables}
        report["unknown_tables"] = sorted(set(manifest["tables"]) - set(live))
        order = [live[n] for n in live if n in manifest["tables"]]
        for table in order:
            _restore_table(zf, engine, table, manifest["tables"][table.name], deferred, report)
        _retry_deferred(engine, deferred, report)
        with engine.connect() as conn:
            for table in order:
                st = report["tables"][table.name]
                st["inserted"] = max(0, _count(conn, table) - st.pop("_before", 0))
        _fix_sequences(engine, order)
        if files_dir:
            report["files"] = _restore_files(zf, Path(files_dir))
    report["backup_id"] = manifest.get("id")
    report["created_at"] = manifest.get("created_at")
    report["rows_inserted"] = sum(t["inserted"] for t in report["tables"].values())
    report["rows_failed"] = sum(t["failed"] for t in report["tables"].values())
    return report
