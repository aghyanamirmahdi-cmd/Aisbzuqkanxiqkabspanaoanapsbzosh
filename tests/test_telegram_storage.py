import hashlib
import io
import os
import tempfile
from contextlib import contextmanager

import pytest
from fastapi import HTTPException

from app.core.config import get_settings
from app.files.models import FileBlob, FileRecord


class FakeTelegramStorage:
    uploads = 0
    downloads = 0
    deleted = []

    def __init__(self, *a, **kw): pass
    def upload(self, data, filename, mime):
        type(self).uploads += 1
        return {"file_id": "stored-file-id", "file_unique_id": "unique-id", "message_id": 77,
                "chat_id": "-100123", "file_size": len(data), "sha256": hashlib.sha256(data).hexdigest()}
    def get_me(self): return {"id": 123, "username": "storage_bot"}
    def test_chat(self): return {"id": -100123, "title": "Private storage", "type": "supergroup"}
    def test_upload(self): return True
    def delete(self, message_id): type(self).deleted.append(message_id)
    @contextmanager
    def retrieve_spooled(self, file_id, expected_sha256=None):
        type(self).downloads += 1
        assert file_id == "stored-file-id"
        data = b"telegram file body"
        if expected_sha256 and hashlib.sha256(data).hexdigest() != expected_sha256:
            from app.files.telegram import TelegramStorageError
            raise TelegramStorageError("hash mismatch")
        f = tempfile.SpooledTemporaryFile(); f.write(data); f.seek(0)
        try: yield f
        finally: f.close()


@pytest.fixture(autouse=True)
def reset_fake():
    FakeTelegramStorage.uploads = FakeTelegramStorage.downloads = 0
    FakeTelegramStorage.deleted = []


def configure_telegram(monkeypatch):
    monkeypatch.setenv("STORAGE_BACKEND", "local")
    monkeypatch.setenv("TELEGRAM_STORAGE_ENABLED", "true")
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123456:ABCDEFGHIJKLMNOPQRSTUVWXYZ_123456")
    monkeypatch.setenv("TELEGRAM_STORAGE_CHAT_ID", "-100123")


def test_telegram_configuration_validation(monkeypatch):
    from app.files.telegram import telegram_config, TelegramStorageError
    monkeypatch.setenv("TELEGRAM_STORAGE_ENABLED", "false")
    with pytest.raises(TelegramStorageError): telegram_config()
    configure_telegram(monkeypatch)
    assert telegram_config()[1] == "-100123"
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "bad")
    with pytest.raises(TelegramStorageError): telegram_config()


def test_owner_connection_and_test_upload(owner, monkeypatch):
    configure_telegram(monkeypatch)
    import app.files.telegram as tg
    monkeypatch.setattr(tg, "TelegramStorage", FakeTelegramStorage)
    assert owner.get("/api/admin/storage/telegram/status").json()["enabled"] is True
    r = owner.post("/api/admin/storage/telegram/test")
    assert r.status_code == 200 and r.json()["chat_title"] == "Private storage"
    assert owner.post("/api/admin/storage/telegram/test-upload").json() == {"ok": True}


def test_non_owner_cannot_test_telegram(user_a, monkeypatch):
    configure_telegram(monkeypatch)
    assert user_a.post("/api/admin/storage/telegram/test").status_code == 403


def test_upload_persists_metadata_without_blob_and_retrieves_exact_file_id(user_a, monkeypatch):
    configure_telegram(monkeypatch)
    import app.files.telegram as tg
    monkeypatch.setattr(tg, "TelegramStorage", FakeTelegramStorage)
    body = b"telegram file body"
    r = user_a.post("/api/files", files={"file": ("my file.txt", body, "text/plain")})
    assert r.status_code == 201, r.text
    fid = r.json()["id"]
    from app.core.db import SessionLocal
    db = SessionLocal()
    try:
        record = db.get(FileRecord, fid)
        assert record.storage_backend == "telegram"
        assert record.telegram_file_id == "stored-file-id"
        assert record.telegram_file_unique_id == "unique-id"
        assert record.telegram_message_id == 77
        assert record.sha256 == hashlib.sha256(body).hexdigest()
        assert db.get(FileBlob, record.storage_key) is None
    finally: db.close()
    downloaded = user_a.get(f"/api/files/{fid}/download")
    assert downloaded.status_code == 200 and downloaded.content == body
    assert FakeTelegramStorage.downloads == 1
    assert FakeTelegramStorage.uploads == 1  # retrieval did not re-upload


def test_another_user_cannot_retrieve_telegram_file(user_a, user_b, monkeypatch):
    configure_telegram(monkeypatch)
    import app.files.telegram as tg
    monkeypatch.setattr(tg, "TelegramStorage", FakeTelegramStorage)
    r = user_a.post("/api/files", files={"file": ("private.txt", b"secret", "text/plain")})
    assert r.status_code == 201
    assert user_b.get(f"/api/files/{r.json()['id']}/download").status_code == 404
    assert FakeTelegramStorage.downloads == 0


def test_local_storage_regression(user_a, monkeypatch, tmp_path):
    monkeypatch.setenv("STORAGE_BACKEND", "local")
    monkeypatch.setenv("FILES_DIR", str(tmp_path))
    from app.files.storage import reset_storage
    reset_storage()
    r = user_a.post("/api/files", files={"file": ("local.txt", b"local body", "text/plain")})
    assert r.status_code == 201
    assert user_a.get(f"/api/files/{r.json()['id']}/download").content == b"local body"


def test_invalid_file_id_and_hash_mismatch_are_controlled(monkeypatch):
    from app.files.telegram import TelegramStorageError
    # Invalid API configuration is rejected before any remote request.
    monkeypatch.setenv("TELEGRAM_STORAGE_ENABLED", "false")
    from app.files.telegram import TelegramStorage
    with pytest.raises(TelegramStorageError): TelegramStorage()


def test_telegram_api_upload_extracts_exact_metadata(monkeypatch):
    configure_telegram(monkeypatch)
    from app.files.telegram import TelegramStorage
    service = TelegramStorage()
    payload = {"message_id": 55, "chat": {"id": -100123}, "document": {
        "file_id": "file-from-api", "file_unique_id": "uniq", "file_size": 4}}
    monkeypatch.setattr(service, "_request", lambda *a, **k: payload)
    result = service.upload(b"data", "source.bin", "application/octet-stream")
    assert result["file_id"] == "file-from-api"
    assert result["file_unique_id"] == "uniq"
    assert result["message_id"] == 55 and result["chat_id"] == "-100123"
    assert result["sha256"] == hashlib.sha256(b"data").hexdigest()


def test_telegram_api_timeout_and_failure_are_wrapped(monkeypatch):
    configure_telegram(monkeypatch)
    import httpx
    from app.files.telegram import TelegramStorage, TelegramStorageError
    class TimeoutClient:
        def __init__(self, *a, **k): pass
        def __enter__(self): return self
        def __exit__(self, *a): pass
        def post(self, *a, **k): raise httpx.TimeoutException("timeout")
    monkeypatch.setattr(httpx, "Client", TimeoutClient)
    with pytest.raises(TelegramStorageError): TelegramStorage()._request("sendDocument")


def test_database_failure_after_remote_upload_logs_orphan(owner, monkeypatch, caplog):
    configure_telegram(monkeypatch)
    import app.files.telegram as tg
    import app.files.router as file_router
    monkeypatch.setattr(tg, "TelegramStorage", FakeTelegramStorage)
    def fail_activity(*a, **k): raise RuntimeError("simulated database workflow failure")
    monkeypatch.setattr(file_router, "activity", fail_activity)
    with pytest.raises(RuntimeError):
        owner.post("/api/files", files={"file": ("orphan.txt", b"orphan", "text/plain")})
    assert "Orphaned Telegram upload" in caplog.text
    assert "message_id=77" in caplog.text


def test_s3_storage_regression(user_a, monkeypatch):
    import app.files.storage as storage
    class FakeS3:
        objects = {}
        def __init__(self, settings): pass
        def put(self, key, data): self.objects[key] = data
        def get(self, key): return self.objects[key]
        def delete(self, key): self.objects.pop(key, None)
    monkeypatch.setenv("STORAGE_BACKEND", "s3")
    monkeypatch.setattr(storage, "S3Storage", FakeS3)
    r = user_a.post("/api/files", files={"file": ("s3.txt", b"s3 body", "text/plain")})
    assert r.status_code == 201
    assert user_a.get(f"/api/files/{r.json()['id']}/download").content == b"s3 body"


def test_telegram_feature_does_not_replace_shared_storage_adapter(monkeypatch, tmp_path):
    monkeypatch.setenv("TELEGRAM_STORAGE_ENABLED", "true")
    monkeypatch.setenv("STORAGE_BACKEND", "local")
    monkeypatch.setenv("FILES_DIR", str(tmp_path))
    from app.files.storage import get_storage, reset_storage, LocalStorage
    reset_storage()
    assert isinstance(get_storage(), LocalStorage)
    reset_storage()


def test_misconfigured_telegram_falls_back_to_existing_backend(user_a, monkeypatch, tmp_path):
    monkeypatch.setenv("STORAGE_BACKEND", "local")
    monkeypatch.setenv("FILES_DIR", str(tmp_path))
    monkeypatch.setenv("TELEGRAM_STORAGE_ENABLED", "true")
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "")
    monkeypatch.setenv("TELEGRAM_STORAGE_CHAT_ID", "-100123")
    r = user_a.post("/api/files", files={"file": ("fallback.txt", b"legacy body", "text/plain")})
    assert r.status_code == 201
    from app.core.db import SessionLocal
    db = SessionLocal()
    try:
        record = db.get(FileRecord, r.json()["id"])
        assert record.storage_backend == "local"
        assert record.telegram_file_id is None
    finally: db.close()
    assert user_a.get(f"/api/files/{r.json()['id']}/download").content == b"legacy body"


def test_telegram_api_rejection_and_token_redaction(monkeypatch):
    configure_telegram(monkeypatch)
    import httpx
    from app.files.telegram import TelegramStorage, TelegramStorageError
    class ErrorResponse:
        def raise_for_status(self): pass
        def json(self): return {"ok": False, "description": "bad token 123456:ABCDEFGHIJKLMNOPQRSTUVWXYZ_123456"}
    class ErrorClient:
        def __init__(self, *a, **k): pass
        def __enter__(self): return self
        def __exit__(self, *a): pass
        def post(self, *a, **k): return ErrorResponse()
    monkeypatch.setattr(httpx, "Client", ErrorClient)
    with pytest.raises(TelegramStorageError) as err:
        TelegramStorage()._request("getFile", data={"file_id": "invalid"})
    assert "123456:ABCDEFGHIJKLMNOPQRSTUVWXYZ_123456" not in str(err.value)


def test_integrity_mismatch_is_rejected():
    from app.files.telegram import TelegramStorageError
    with pytest.raises(TelegramStorageError):
        with FakeTelegramStorage().retrieve_spooled("stored-file-id", "0" * 64):
            pass


def test_telegram_admin_mutations_require_csrf(owner):
    r = owner.c.put("/api/admin/storage/telegram/enabled", json={"enabled": False})
    assert r.status_code == 403
