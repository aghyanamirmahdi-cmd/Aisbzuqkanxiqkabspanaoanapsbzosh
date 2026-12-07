"""S5: API مدیریت، سلامت سامانه، پاک‌سازی داده‌ی آزمایشی، نگهداری و کاور. (نوشته شده؛ در محیط نویسنده اجرا نشده)"""
import struct
import zlib
from datetime import timedelta

from app.core import db as dbm
from app.core.db import utcnow
from app.modules.impl.study_space import retention
from app.modules.impl.study_space.models import SSRoom

B = "/api/m/study-space"


def mk(c, **kw):
    r = c.post(f"{B}/rooms", json={"title": "اتاق تست", "visibility": "private", **kw})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def png():
    raw = b"\x00\xff\x00\x00"
    ch = lambda t, d: struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)
    return (b"\x89PNG\r\n\x1a\n" + ch(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0))
            + ch(b"IDAT", zlib.compress(raw + b"\x00\x00")) + ch(b"IEND", b""))


def test_admin_endpoints_require_staff(user_a):
    for url in ("/admin/overview", "/admin/rooms", "/admin/users", "/admin/reports", "/admin/activity", "/admin/health"):
        assert user_a.get(B + url).status_code == 403, url
    assert user_a.post(f"{B}/admin/health/run").status_code == 403
    assert user_a.post(f"{B}/admin/health/cleanup").status_code == 403
    assert user_a.post(f"{B}/admin/retention/run").status_code == 403


def test_overview_and_room_management(owner, user_a, user_b):
    rid = mk(user_a, visibility="public")
    ov = owner.get(f"{B}/admin/overview").json()
    assert ov["rooms"]["active"] >= 1 and ov["rooms"]["public"] >= 1 and "test_data" in ov
    lst = owner.get(f"{B}/admin/rooms?q=اتاق").json()
    assert lst["total"] >= 1 and any(r["id"] == rid and r["owner"]["name"] for r in lst["rooms"])
    d = owner.get(f"{B}/admin/rooms/{rid}").json()
    assert d["title"] == "اتاق تست" and d["members"][0]["role"] == "owner" and "messages" not in d
    assert owner.patch(f"{B}/admin/rooms/{rid}", json={"visibility": "private"}).json()["visibility"] == "private"
    assert owner.patch(f"{B}/admin/rooms/{rid}", json={"status": "disabled"}).json()["status"] == "disabled"
    assert user_a.get(f"{B}/rooms/{rid}/poll").status_code == 409          # اتاق غیرفعال
    assert owner.patch(f"{B}/admin/rooms/{rid}", json={"status": "active"}).json()["status"] == "active"
    assert owner.post(f"{B}/admin/rooms/{rid}/end-session").json()["ok"]
    assert owner.post(f"{B}/admin/rooms/{rid}/delete", json={"confirm_title": "غلط"}).status_code == 422
    assert owner.post(f"{B}/admin/rooms/{rid}/delete", json={"confirm_title": "اتاق تست"}).status_code == 200
    assert user_a.get(f"{B}/rooms/{rid}").status_code == 404
    acts = owner.get(f"{B}/admin/activity").json()["activity"]
    assert any(a["action"] == "study_space.admin.room.delete" for a in acts)


def test_user_limits_and_revoke(owner, user_a, user_b):
    ua = owner.get(f"{B}/admin/users?q=a@example").json()["users"][0]
    assert ua["email"] == "a@example.test" and ua["limits"]["banned"] is False
    me = owner.get(f"{B}/admin/users?q=owner@").json()["users"][0]
    assert owner.put(f"{B}/admin/users/{me['id']}/limits", json={"banned": True}).status_code in (403, 409)
    rid = mk(user_b, visibility="public")
    assert user_a.post(f"{B}/rooms/{rid}/join", json={}).status_code == 200
    r = owner.put(f"{B}/admin/users/{ua['id']}/limits", json={"banned": True, "reason": "x"})
    assert r.status_code == 200 and r.json()["limits"]["banned"] is True
    assert user_a.get(f"{B}/rooms").status_code == 403 and user_a.post(f"{B}/rooms", json={"title": "x"}).status_code == 403
    assert owner.put(f"{B}/admin/users/{ua['id']}/limits", json={"banned": False, "upload_quota_mb": 5}).json()["limits"]["upload_quota_mb"] == 5
    assert owner.put(f"{B}/admin/users/{ua['id']}/limits", json={"upload_quota_mb": 99999}).status_code == 422
    out = owner.post(f"{B}/admin/users/{ua['id']}/revoke").json()
    assert out["ok"] and user_a.get(f"{B}/rooms/{rid}").status_code == 403
    det = owner.get(f"{B}/admin/users/{ua['id']}").json()
    assert det["limits"]["banned"] is True and det["member_rooms"] == []


def test_reports_resolution(owner, user_a, user_b):
    rid = mk(user_a); tok = user_a.post(f"{B}/rooms/{rid}/invites", json={}).json()["token"]
    assert user_b.post(f"{B}/invites/join", json={"token": tok}).status_code == 200
    mid = user_b.post(f"{B}/rooms/{rid}/messages", json={"body": "bad"}).json()["id"]
    assert user_a.post(f"{B}/rooms/{rid}/messages/{mid}/report", json={"reason": "r"}).status_code == 201
    rep = owner.get(f"{B}/admin/reports").json()["reports"][0]
    assert rep["message_body"] == "bad" and rep["room_title"] == "اتاق تست"
    assert owner.post(f"{B}/admin/reports/{rep['id']}/resolve", json={"action": "delete_message"}).status_code == 200
    assert owner.get(f"{B}/admin/reports?status=open").json()["reports"] == []
    assert owner.get(f"{B}/admin/reports?status=resolved").json()["reports"][0]["message_body"] == ""


def test_health_run_and_cleanup_keep_real_data(owner, user_a):
    real = mk(user_a, visibility="public")
    r = owner.post(f"{B}/admin/health/run", json={}).json()
    assert [x["key"] for x in r["results"]][0] == "create_room" and len(r["results"]) == 16
    assert r["ok"], [x for x in r["results"] if not x["ok"]]
    st = owner.get(f"{B}/admin/health").json()
    assert st["last"]["ok"] and st["test_data"] == {"rooms": 0, "files": 0, "users": 0, "logs": 0, "results": 0}
    assert user_a.get(f"{B}/rooms/{real}").status_code == 200              # داده‌ی واقعی دست‌نخورده
    r2 = owner.post(f"{B}/admin/health/run", json={"keep": True}).json()
    assert r2["ok"] and owner.get(f"{B}/admin/health").json()["test_data"]["rooms"] > 0
    assert owner.post(f"{B}/admin/health/cleanup").json()["deleted"]["rooms"] > 0
    assert owner.get(f"{B}/admin/health").json()["test_data"]["rooms"] == 0
    assert user_a.get(f"{B}/rooms/{real}").status_code == 200
    assert owner.get(f"{B}/admin/users?q=health.studyspace").json()["total"] == 0


def test_cover_upload_visibility_and_validation(user_a, user_b):
    pub, priv = mk(user_a, visibility="public"), mk(user_a)
    bad = user_a.put(f"{B}/rooms/{pub}/cover", files={"file": ("x.png", b"<svg onload=1>", "image/png")})
    assert bad.status_code == 415
    big = user_a.put(f"{B}/rooms/{pub}/cover", files={"file": ("x.png", png() + b"0" * 1100000, "image/png")})
    assert big.status_code == 413
    assert user_b.put(f"{B}/rooms/{pub}/cover", files={"file": ("x.png", png(), "image/png")}).status_code == 404
    ok = user_a.put(f"{B}/rooms/{pub}/cover", files={"file": ("x.png", png(), "text/html")})
    assert ok.status_code == 200 and ok.json()["cover"].endswith("?v=1")
    g = user_b.get(f"{B}/rooms/{pub}/cover")                                 # عمومی: برای هر کاربر واردشده
    assert g.status_code == 200 and g.headers["content-type"] == "image/png" and g.headers["x-content-type-options"] == "nosniff"
    assert [r for r in user_b.get(f"{B}/rooms").json()["rooms"] if r["id"] == pub][0]["cover"].endswith("?v=1")
    assert user_a.put(f"{B}/rooms/{priv}/cover", files={"file": ("x.png", png(), "image/png")}).status_code == 200
    assert user_b.get(f"{B}/rooms/{priv}/cover").status_code == 404
    assert user_a.delete(f"{B}/rooms/{pub}/cover").status_code == 200
    assert user_b.get(f"{B}/rooms/{pub}/cover").status_code == 404


def test_room_list_sort_total_and_retention(user_a, user_b, owner):
    a, b = mk(user_a, visibility="public", title="الف"), mk(user_b, visibility="public", title="ب")
    r = user_a.get(f"{B}/rooms?sort=new").json()
    assert r["total"] == 2 and [x["id"] for x in r["rooms"]] == [b, a]
    assert user_a.get(f"{B}/rooms?sort=members&limit=1").json()["total"] == 2
    db = dbm.SessionLocal()
    try:
        room = db.get(SSRoom, a); room.last_active_at = utcnow() - timedelta(days=60); db.commit()
        out = retention.sweep(db); db.commit()
        assert out["closed"] == 1 and db.get(SSRoom, a).status == "closed" and db.get(SSRoom, b).status == "active"
    finally:
        db.close()
    assert owner.post(f"{B}/admin/retention/run").status_code == 200
