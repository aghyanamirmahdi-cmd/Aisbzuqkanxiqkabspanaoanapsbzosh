# Telegram Storage Implementation — Baseline Report

## Scope inspected

- `app/files/models.py`: `FileRecord` and `FileBlob`
- `app/files/storage.py`: `LocalStorage`, `DbStorage`, `S3Storage`, shared `get_storage()` factory
- `app/files/router.py`: authenticated `/api/files` upload, owner-scoped list/download/delete
- `app/core/config.py`, `.env.example`: existing environment configuration
- `app/admin/router.py`, `app/core/deps.py`, `app/core/security.py`: owner authorization and global CSRF dependency
- `app/main.py`, `migrations/`: app startup, SQLite additive schema handling, Alembic chain
- `app/static/admin.html`, `app/static/admin.js`: owner settings navigation and UI patterns
- `app/modules/impl/study_space/library.py` and `models.py`: separate `SSFile` contract using the shared storage adapter

## Baseline findings

1. `FileRecord` originally contained owner, name, category, MIME type, size, storage key, and creation time. `FileBlob` stored DB-backed bytes.
2. The shared storage adapter was synchronous and used by both `/api/files` and StudySpace. StudySpace stores its own `SSFile` metadata and authorization state; it does not use `FileRecord`.
3. The original upload endpoint enforces category, `MAX_UPLOAD_MB`, and per-user quota, then reads the upload into memory and writes through the selected shared backend.
4. The original download endpoint calls `_own()` before retrieving bytes. The endpoint did not implement HTTP Range support.
5. The admin panel is owner-gated; API protection uses `require_owner`, and the application applies `csrf_protect` globally to mutating methods.
6. SQLite startup uses `create_all()` plus additive `ALTER TABLE` handling; non-SQLite deployments use Alembic when migrations are enabled.

## Design decision

Telegram is integrated only into the existing `FileRecord` API. It is intentionally not installed as the shared `get_storage()` adapter because StudySpace's separate `SSFile` model has no Telegram metadata fields and must remain unchanged. `STORAGE_BACKEND` remains local/db/s3 for shared modules. When `TELEGRAM_STORAGE_ENABLED=true` and the owner runtime toggle is enabled, new `/api/files` uploads use Telegram; otherwise they use the existing shared backend. Every `FileRecord` stores its own backend to keep retrieval stable.

## Original modules intentionally not modified

Authentication, users/roles, Entitlements, subscriptions/payments, Question Bank, Anki, MindTrack, Smart Screen, StudySpace business logic, and existing file ownership/visibility rules. `app/main.py` was changed only to add non-destructive SQLite columns for the `files` table, matching the Alembic migration.
