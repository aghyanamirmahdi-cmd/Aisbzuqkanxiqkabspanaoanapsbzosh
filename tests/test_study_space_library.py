import pytest

B = "/api/m/study-space"
PDF = b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF"
HTML = "<!doctype html><html><body><script>1</script>سلام</body></html>".encode()


def up(c, name="a.pdf", data=PDF, **form):
    return c.post(f"{B}/library/files", files={"file": (name, data, "application/octet-stream")}, data=form)


def room(c, **kw):
    r = c.post(f"{B}/rooms", json={"title": "اتاق", "visibility": "public", **kw}); assert r.status_code == 201
    return r.json()["id"]


def blob(c, fid):
    u = c.post(f"{B}/library/files/{fid}/url")
    return u, (c.get(u.json()["url"]) if u.status_code == 200 else None)


@pytest.fixture()
def user_c(new_client):
    c = new_client(); assert c.register("c@example.test").status_code == 201; return c


def test_upload_validation(user_a):
    assert up(user_a).status_code == 201
    assert up(user_a, "x.exe", b"MZ\x90\x00").status_code == 415
    assert up(user_a, "fake.pdf", b"MZ\x90\x00 not pdf").status_code == 415      # پسوند جعلی
    assert up(user_a, "e.pdf", b"").status_code in (415, 422)
    assert up(user_a, "n.html", HTML).status_code == 403                          # HTML به‌طور پیش‌فرض خاموش


def test_size_and_quota(owner, user_a):
    owner.patch(f"{B}/admin/settings", json={"max_file_mb": 1, "upload_quota_mb": 1})
    assert up(user_a, "big.pdf", PDF + b"0" * (1024 * 1024)).status_code == 413
    big = PDF + b"0" * (700 * 1024)
    assert up(user_a, "1.pdf", big).status_code == 201
    assert up(user_a, "2.pdf", big).status_code == 413                            # سهمیه


def test_private_file_acl_and_signed_url(user_a, user_b):
    fid = up(user_a).json()["id"]
    assert user_b.get(f"{B}/library/files/{fid}").status_code == 404
    assert fid not in [f["id"] for f in user_b.get(f"{B}/library/files").json()["files"]]
    assert user_b.post(f"{B}/library/files/{fid}/url").status_code == 404
    u, r = blob(user_a, fid)
    assert r.status_code == 200 and r.content == PDF and r.headers["content-type"] == "application/pdf"
    assert "no-store" in r.headers["cache-control"]
    assert user_b.get(u.json()["url"]).status_code == 404                           # توکن کاربر دیگر
    assert user_a.get(u.json()["url"] + "x").status_code == 404                     # امضای دستکاری‌شده
    assert user_a.get(u.json()["url"] + "?dl=1").status_code == 200                 # مالک می‌تواند دانلود کند


def test_public_file_and_download_flag(user_a, user_b):
    fid = up(user_a, access="public").json()["id"]
    u, r = blob(user_b, fid)
    assert r.status_code == 200
    assert user_b.get(u.json()["url"] + "?dl=1").status_code == 403                 # بدون اجازه‌ی مالک
    user_a.patch(f"{B}/library/files/{fid}", json={"allow_download": True})
    assert user_b.get(u.json()["url"] + "?dl=1").status_code == 200


def test_revocation_on_private_and_delete(user_a, user_b):
    fid = up(user_a, access="public").json()["id"]
    u, _ = blob(user_b, fid)
    user_a.patch(f"{B}/library/files/{fid}", json={"access": "private"})
    assert user_b.get(u.json()["url"]).status_code == 404                           # لغو فوری با همان لینک
    user_a.patch(f"{B}/library/files/{fid}", json={"access": "public"})
    assert user_b.get(u.json()["url"]).status_code == 200
    assert user_b.delete(f"{B}/library/files/{fid}").status_code == 404
    assert user_a.delete(f"{B}/library/files/{fid}").status_code == 200
    assert user_b.get(u.json()["url"]).status_code == 404


def test_room_share_and_book(user_a, user_b, user_c):
    rid = room(user_a)
    user_b.post(f"{B}/rooms/{rid}/join", json={})
    fid = up(user_a).json()["id"]
    assert user_b.post(f"{B}/library/files/{fid}/url").status_code == 404
    assert user_a.put(f"{B}/rooms/{rid}/book", json={"file_id": fid}).status_code == 200
    assert user_a.get(f"{B}/library/files/{fid}").json()["access"] == "room"        # اشتراک = دسترسی اعضای اتاق
    assert user_b.get(f"{B}/rooms/{rid}").json()["room"]["book_id"] == fid
    _, r = blob(user_b, fid); assert r.status_code == 200
    assert user_c.post(f"{B}/library/files/{fid}/url").status_code == 404           # غیرعضو
    assert user_b.put(f"{B}/rooms/{rid}/book", json={"file_id": fid}).status_code == 403
    assert user_a.patch(f"{B}/library/files/{fid}", json={"access": "private"}).status_code == 200
    assert user_a.get(f"{B}/rooms/{rid}").json()["room"]["book_id"] is None        # کتاب اتاق هم برداشته شد
    assert blob(user_b, fid)[0].status_code == 404


def test_cannot_book_someone_elses_room_file(user_a, user_b):
    ra = room(user_a)
    rb = room(user_b, title="اتاق b")
    fid = up(user_a, access="private").json()["id"]
    assert user_b.put(f"{B}/rooms/{rb}/book", json={"file_id": fid}).status_code == 404


def test_html_isolated_and_moderated(owner, user_a, user_b):
    assert owner.patch(f"{B}/admin/settings", json={"allow_html_upload": True}).status_code == 200
    r = up(user_a, "t.html", HTML, access="public"); assert r.status_code == 201 and r.json()["status"] == "pending"
    fid = r.json()["id"]
    assert user_b.post(f"{B}/library/files/{fid}/url").status_code == 404           # تا تأیید دیده نمی‌شود
    assert user_b.get(f"{B}/admin/library/pending").status_code == 403
    assert owner.get(f"{B}/admin/library/pending").json()["files"][0]["id"] == fid
    assert owner.post(f"{B}/admin/library/{fid}/approve").status_code == 200
    u, resp = blob(user_b, fid)
    csp = resp.headers["content-security-policy"]
    assert "sandbox" in csp and "allow-same-origin" not in csp and "default-src 'none'" in csp
    assert resp.headers["x-frame-options"] == "SAMEORIGIN" and resp.headers["content-type"].startswith("text/html")


def test_staff_cannot_read_private_content_but_can_delete(owner, user_a):
    fid = up(user_a).json()["id"]
    assert owner.get(f"{B}/library/files/{fid}").status_code == 200                 # فراداده برای نظارت
    assert owner.post(f"{B}/library/files/{fid}/url").status_code == 404            # محتوا نه
    assert owner.delete(f"{B}/library/files/{fid}").status_code == 200


def test_global_headers_still_applied(user_a):
    r = user_a.get(f"{B}/me")
    assert r.headers["x-frame-options"] == "DENY" and "default-src 'self'" in r.headers["content-security-policy"]
