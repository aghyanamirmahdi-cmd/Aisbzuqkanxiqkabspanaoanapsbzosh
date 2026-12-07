"""بک‌آپ تلگرام: همهٔ تماس‌های Telegram با FakeTelegram شبیه‌سازی می‌شود (هیچ درخواست واقعی ارسال نمی‌شود)."""
import io
import json
import os
import zipfile

import pytest
from sqlalchemy import select

from app.backup import codec, service
from app.backup.telegram import BackupTelegramError
from app.core import db as dbm
from app.core.config import get_settings
from app.core.models import Setting
from app.files.models import FileBlob
from app.users.models import User


class FakeTelegram:
    def __init__(self):
        self.msgs, self.pinned, self._id = {}, [], 100
        self.fail_pin = False
        self.chat_error = None

    def _new(self, **kw):
        self._id += 1
        self.msgs[self._id] = {"file_id": f"F{self._id}", **kw}
        return self._id

    def send_document(self, filename, data, caption):
        mid = self._new(name=filename, data=data, caption=caption)
        return {"message_id": mid, "file_id": self.msgs[mid]["file_id"], "file_size": len(data)}

    def pin(self, mid):
        if self.fail_pin:
            raise BackupTelegramError("no rights", "no_admin_rights")
        self.pinned.append(mid)

    def unpin(self, mid):
        if mid in self.pinned:
            self.pinned.remove(mid)

    def delete(self, mid):
        self.msgs.pop(mid, None)

    def get_chat(self):
        if self.chat_error:
            raise BackupTelegramError("down", self.chat_error)
        if not self.pinned:
            return {"id": -100123, "type": "supergroup"}
        m = self.msgs[self.pinned[-1]]
        return {"id": -100123, "pinned_message": {"message_id": self.pinned[-1], "caption": m.get("caption", ""),
                                                   "document": {"file_id": m["file_id"]}}}

    def forward(self, mid):
        src = self.msgs.get(mid)
        if not src:
            raise BackupTelegramError("gone", "message_gone")
        new = self._new(name=src["name"], data=src["data"], caption=src["caption"])
        return {"message_id": new, "file_id": self.msgs[new]["file_id"]}

    def download(self, file_id, fp, max_bytes=20 * 1024 * 1024):
        data = next(m["data"] for m in self.msgs.values() if m["file_id"] == file_id)
        assert len(data) <= max_bytes
        fp.write(data)
        return len(data)


def make_cfg(part_bytes=18 * 1024 * 1024, keep_last=0, skip_unchanged=False):
    return service.BackupConfig(enabled=True, token="123:abc", chat_id="-100123", api_base="https://api.telegram.org",
                                interval=60, part_bytes=part_bytes, max_total_bytes=1 << 30, keep_last=keep_last,
                                skip_unchanged=skip_unchanged, files_dir=get_settings().files_dir, storage_backend="db")


@pytest.fixture()
def tg(monkeypatch):
    fake = FakeTelegram()
    monkeypatch.setattr(service, "_client", lambda cfg: fake)
    monkeypatch.setattr(service, "load_config", lambda: make_cfg())
    service._restore_done = False
    return fake


def _wipe_db():
    """شبیه‌سازی Restart روی سرویس رایگان: دیتابیس کاملاً تازه (فقط ساختار جدول‌ها)."""
    dbm.init_engine("sqlite+pysqlite://")
    dbm.Base.metadata.create_all(dbm.get_engine())


def _emails():
    db = dbm.SessionLocal()
    try:
        return {u.email: u for u in db.scalars(select(User)).all()}
    finally:
        db.close()


def test_backup_sends_zip_and_pins_only_latest(app, user_a, tg):
    r1 = service.run_backup_once()
    assert r1["ok"] and r1["parts"] == 1 and r1["pinned"]
    r2 = service.run_backup_once()
    assert r2["ok"]
    assert tg.pinned == [max(tg.msgs)]                                          # فقط آخرین بک‌آپ پین است
    msg = tg.msgs[tg.pinned[0]]
    z = zipfile.ZipFile(io.BytesIO(msg["data"]))
    manifest = json.loads(z.read("manifest.json"))
    assert manifest["tables"]["users"]["rows"] >= 2 and codec.parse_caption(msg["caption"])
    assert b"backup_state" not in z.read("tables/settings.jsonl")                # وضعیت بک‌آپ داخل خودش نمی‌رود


def test_restore_into_wiped_db_merges_everything(app, user_a, tg):
    db = dbm.SessionLocal(); db.add(FileBlob(key="k1", data=b"x" * 5000)); db.commit(); db.close()
    assert service.run_backup_once()["ok"]
    _wipe_db()
    service._restore_done = False
    res = service.startup_restore()
    assert res["status"] == "restored" and res["rows_failed"] == 0
    users = _emails()
    assert "a@example.com" in users and "owner@example.com" in users
    db = dbm.SessionLocal()
    try:
        assert bytes(db.get(FileBlob, "k1").data) == b"x" * 5000
    finally:
        db.close()
    assert service.run_backup_once()["ok"]                                       # بعد از ادغام، چرخهٔ عادی ادامه دارد


def test_merge_keeps_existing_rows(app, user_a, tg):
    assert service.run_backup_once()["ok"]
    _wipe_db()
    db = dbm.SessionLocal()
    db.add(User(id=1, email="other@example.com", name="Existing", password_hash="x", role="user"))
    db.commit(); db.close()
    service._restore_done = False
    assert service.startup_restore()["status"] == "restored"
    users = _emails()
    assert users["other@example.com"].name == "Existing"                         # ردیف موجود بازنویسی نشد
    assert "a@example.com" in users                                              # ردیف گم‌شده اضافه شد


def test_multipart_backup_roundtrip(app, user_a, tg, monkeypatch):
    monkeypatch.setattr(service, "load_config", lambda: make_cfg(part_bytes=3000))
    db = dbm.SessionLocal(); db.add(FileBlob(key="big", data=os.urandom(20000))); db.commit(); db.close()
    res = service.run_backup_once()
    assert res["ok"] and res["parts"] > 1
    meta = codec.parse_caption(tg.msgs[tg.pinned[0]]["caption"])
    assert meta["n"] == res["parts"] and len(meta["m"]) == res["parts"] - 1
    sent_count = len(tg.msgs)
    _wipe_db(); service._restore_done = False
    assert service.startup_restore()["status"] == "restored"
    assert len(tg.msgs) == sent_count                                            # نسخه‌های فورواردِ موقت پاک شدند
    db = dbm.SessionLocal()
    try:
        assert len(bytes(db.get(FileBlob, "big").data)) == 20000
    finally:
        db.close()


def test_no_new_backup_until_pinned_check_succeeds(app, user_a, tg):
    tg.chat_error = "network"
    res = service.run_backup_once()
    assert not res["ok"] and tg.msgs == {} and tg.pinned == []                   # بک‌آپ سالم قدیمی با بک‌آپ خالی عوض نمی‌شود
    assert service.load_state()["last_error"]["code"] == "network"
    tg.chat_error = None
    assert service.run_backup_once()["ok"]


def test_foreign_pinned_message_is_ignored(tg):
    mid = tg._new(name="x.pdf", data=b"%PDF", caption="hello")
    tg.pinned.append(mid)
    assert service.find_pinned(tg) is None


def test_pin_failure_is_reported(app, user_a, owner, tg):
    tg.fail_pin = True
    res = service.run_backup_once()
    assert res["ok"] and res["pinned"] is False and res["pin_error"] == "no_admin_rights"
    st = owner.get("/api/admin/backup/status").json()
    assert any("Pin" in h["text"] for h in st["hints"])


def test_skip_unchanged_and_keep_last(app, user_a, tg, monkeypatch):
    monkeypatch.setattr(service, "load_config", lambda: make_cfg(skip_unchanged=True))
    assert service.run_backup_once()["ok"]
    assert service.run_backup_once().get("skipped") == "unchanged"
    assert len(tg.msgs) == 1
    monkeypatch.setattr(service, "load_config", lambda: make_cfg(keep_last=2))
    for _ in range(4):
        assert service.run_backup_once("manual")["ok"]
    assert len(tg.msgs) == 2 and len(tg.pinned) == 1


def test_local_files_are_backed_up_and_restored(app, tg):
    root = get_settings().files_dir
    path = os.path.join(root, "sub", "a.txt")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(b"hello")
    assert service.run_backup_once()["ok"]
    os.remove(path)
    res = service.restore_from_pin(force=True)
    assert res["status"] == "restored" and res["files"]["restored"] >= 1
    assert open(path, "rb").read() == b"hello"


def test_admin_api_owner_only(app, owner, user_a, tg):
    assert user_a.get("/api/admin/backup/status").status_code == 403
    assert user_a.post("/api/admin/backup/run").status_code == 403
    assert owner.get("/api/admin/backup/status").json()["configured"] is True
    assert owner.post("/api/admin/backup/run").json()["ok"] is True
    assert owner.post("/api/admin/backup/restore").json()["status"] == "restored"
