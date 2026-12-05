def test_notes_isolated(user_a, user_b):
    nid = user_a.post("/api/me/notes", json={"title": "secret", "body": "x"}).json()["id"]
    assert user_b.get("/api/me/notes").json() == []
    assert user_b.put(f"/api/me/notes/{nid}", json={"title": "h", "body": "h"}).status_code == 404
    assert user_b.delete(f"/api/me/notes/{nid}").status_code == 404
    assert len(user_a.get("/api/me/notes").json()) == 1


def test_files_private(user_a, user_b):
    r = user_a.post("/api/files", files={"file": ("a.txt", b"hello", "text/plain")}, data={"category": "docs"})
    assert r.status_code == 201
    fid = r.json()["id"]
    assert user_a.get(f"/api/files/{fid}/download").content == b"hello"
    assert user_b.get(f"/api/files/{fid}/download").status_code == 404
    assert user_b.delete(f"/api/files/{fid}").status_code == 404
    assert user_b.get("/api/files").json()["files"] == []


def test_flashcards_isolated(user_a, user_b):
    cid = user_a.post("/api/m/study/cards", json={"front": "q", "back": "a"}).json()["id"]
    assert user_b.get("/api/m/study/cards").json() == []
    assert user_b.post(f"/api/m/study/cards/{cid}/review", json={"correct": True}).status_code == 404
    assert user_a.post(f"/api/m/study/cards/{cid}/review", json={"correct": True}).json()["box"] == 1


def test_upload_size_limit(user_a, monkeypatch):
    monkeypatch.setenv("MAX_UPLOAD_MB", "1")
    r = user_a.post("/api/files", files={"file": ("big.bin", b"0" * (1024 * 1024 + 5))})
    assert r.status_code == 413


def test_admin_overview_has_no_private_content(owner, user_a):
    user_a.post("/api/me/notes", json={"title": "PRIVATE-TITLE", "body": "PRIVATE-BODY"})
    uid = user_a.get("/api/auth/me").json()["user"]["id"]
    r = owner.get(f"/api/admin/users/{uid}/overview")
    assert r.status_code == 200 and "PRIVATE" not in r.text and r.json()["notes_count"] == 1


def test_notifications_targeting(owner, user_a, user_b):
    ida = user_a.get("/api/auth/me").json()["user"]["id"]
    owner.post("/api/admin/notifications", json={"title": "all"})
    owner.post("/api/admin/notifications", json={"title": "only-a", "user_id": ida})
    assert {n["title"] for n in user_a.get("/api/notifications").json()} == {"all", "only-a"}
    assert {n["title"] for n in user_b.get("/api/notifications").json()} == {"all"}


def test_db_storage_backend(user_a, user_b, monkeypatch):
    from app.files.storage import reset_storage
    monkeypatch.setenv("STORAGE_BACKEND", "db"); reset_storage()
    fid = user_a.post("/api/files", files={"file": ("b.bin", b"\x00\x01data", "application/octet-stream")}).json()["id"]
    assert user_a.get(f"/api/files/{fid}/download").content == b"\x00\x01data"
    assert user_b.get(f"/api/files/{fid}/download").status_code == 404
    assert user_a.delete(f"/api/files/{fid}").status_code == 204
    reset_storage()
