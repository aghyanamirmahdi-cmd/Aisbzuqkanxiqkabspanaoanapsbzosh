"""StudySpace S4: حضور/جلسه‌ی مطالعه، polling، مطالعه‌ی گروهی، تایمر (سرور)، نگاه زنده و نتیجه‌ی تست."""
from datetime import timedelta

import pytest

from app.core.db import SessionLocal, utcnow
from app.modules.impl.study_space.models import SSMember, SSPersonalTimer, SSTimer

B = "/api/m/study-space"
PDF = b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF"
HTML = ("<!doctype html><html><head><title>t</title></head><body><p>سوال</p>"
        "<script>1</script></body></html>").encode()


@pytest.fixture()
def user_c(new_client):
    c = new_client(); assert c.register("c@example.test").status_code == 201; return c


def mk(c, **kw):
    r = c.post(f"{B}/rooms", json={"title": "اتاق تست", "visibility": "public", **kw}); assert r.status_code == 201
    return r.json()["id"]


def join(c, rid):
    assert c.post(f"{B}/rooms/{rid}/join", json={}).status_code == 200


def hb(c, rid, **kw):
    return c.post(f"{B}/rooms/{rid}/presence", json={"state": "reading", **kw})


def uid_of(c, rid, role="owner"):
    return [m["user_id"] for m in c.get(f"{B}/rooms/{rid}/members").json()["members"] if m["role"] == role][0]


def db_edit(fn):
    with SessionLocal() as db:
        fn(db); db.commit()


def shift_session(rid, uid, minutes, last_seen_ago=None):
    def f(db):
        m = db.query(SSMember).filter_by(room_id=rid, user_id=uid).one()
        now = utcnow()
        m.session_started_at = now - timedelta(minutes=minutes)
        if last_seen_ago is not None:
            m.last_seen = now - timedelta(minutes=last_seen_ago)
    db_edit(f)


def upload(c, name, data, **form):
    r = c.post(f"{B}/library/files", files={"file": (name, data, "application/octet-stream")}, data=form)
    assert r.status_code == 201, r.text
    return r.json()["id"]


def html_book(owner, host, rid):
    """HTML توسط کاربر عادی بارگذاری، توسط ادمین سایت تأیید و به‌عنوان کتاب اتاق تنظیم می‌شود."""
    assert owner.patch(f"{B}/admin/settings", json={"allow_html_upload": True}).status_code == 200
    fid = upload(host, "t.html", HTML)
    assert owner.post(f"{B}/admin/library/{fid}/approve").status_code == 200
    assert host.put(f"{B}/rooms/{rid}/book", json={"file_id": fid}).status_code == 200
    return fid


# ---------- جلسه‌ی مطالعه و آمار ----------
def test_session_minutes_are_computed_by_server(user_a):
    rid = mk(user_a)
    r = hb(user_a, rid, page=3).json()
    assert r["ok"] and r["session_open"] and r["now_ms"] > 0
    shift_session(rid, uid_of(user_a, rid), 10)
    assert hb(user_a, rid, state="break").json()["session_open"] is False
    s = user_a.get(f"{B}/study/stats").json()
    assert s["minutes"] == 10 and s["sessions"] == 1 and s["history"][0]["page_to"] == 3
    # زیر ۱ دقیقه ثبت نمی‌شود
    hb(user_a, rid); hb(user_a, rid, state="away")
    assert user_a.get(f"{B}/study/stats").json()["sessions"] == 1


def test_disconnect_closes_at_last_seen_not_at_return(user_a):
    rid = mk(user_a)
    hb(user_a, rid)
    shift_session(rid, uid_of(user_a, rid), 30, last_seen_ago=20)
    s = user_a.get(f"{B}/study/stats").json()          # آمار، جلسه‌ی رهاشده را در آخرین دیده‌شدن می‌بندد
    assert s["minutes"] == 10 and s["sessions"] == 1


def test_invalid_presence_input_and_foreign_book_ignored(user_a):
    rid = mk(user_a)
    assert hb(user_a, rid, page=0).status_code == 422
    assert hb(user_a, rid, state="hacking").status_code == 422
    assert hb(user_a, rid, file_id=999999).status_code == 200          # کتاب غیر اتاق نادیده گرفته می‌شود
    with SessionLocal() as db:
        assert db.query(SSMember).filter_by(room_id=rid).one().file_id is None


def test_leave_and_kick_close_session_and_block_api(user_a, user_b):
    rid = mk(user_a)
    join(user_b, rid)
    hb(user_b, rid, page=2)
    bid = uid_of(user_a, rid, "member")
    shift_session(rid, bid, 12)
    assert user_a.post(f"{B}/rooms/{rid}/members/{bid}/kick").status_code == 200
    assert user_b.get(f"{B}/study/stats").json()["minutes"] == 12      # دقیقه‌ها از دست نمی‌روند
    assert hb(user_b, rid).status_code == 404 and user_b.get(f"{B}/rooms/{rid}/poll").status_code == 404
    assert user_b.patch(f"{B}/rooms/{rid}/me", json={"share_page": True}).status_code == 404


def test_room_stats_only_for_host_and_only_in_room(user_a, user_b):
    rid = mk(user_a)
    join(user_b, rid)
    hb(user_b, rid); shift_session(rid, uid_of(user_a, rid, "member"), 7); hb(user_b, rid, state="away")
    st = user_a.get(f"{B}/rooms/{rid}/stats").json()
    assert st["total_minutes"] == 7 and st["members"][0]["minutes"] == 7
    assert user_b.get(f"{B}/rooms/{rid}/stats").status_code == 403


# ---------- رضایت و مطالعه‌ی گروهی ----------
def test_page_visible_only_with_consent_and_room_permission(user_a, user_b):
    rid = mk(user_a)
    join(user_b, rid)
    hb(user_b, rid, page=7)
    pg = lambda: [m for m in user_a.get(f"{B}/rooms/{rid}/poll").json()["presence"] if not m["role"] == "owner"][0]["page"]
    assert pg() is None
    assert user_b.patch(f"{B}/rooms/{rid}/me", json={"share_page": True}).status_code == 200
    assert pg() == 7
    user_a.patch(f"{B}/rooms/{rid}", json={"allow_share_page": False})
    assert pg() is None                                               # میزبان اشتراک را بسته
    assert user_b.patch(f"{B}/rooms/{rid}/me", json={"following": True}).status_code == 403
    assert user_b.patch(f"{B}/rooms/{rid}/me", json={"share_page": False}).status_code == 200   # پس‌گرفتن همیشه آزاد است


def test_follow_host_is_opt_in_and_never_moves_anyone(user_a, user_b):
    rid = mk(user_a)
    join(user_b, rid)
    fid = upload(user_a, "a.pdf", PDF)
    assert user_a.put(f"{B}/rooms/{rid}/book", json={"file_id": fid}).status_code == 200
    assert user_b.put(f"{B}/rooms/{rid}/host-page", json={"page": 5}).status_code == 403
    assert user_b.post(f"{B}/rooms/{rid}/group", json={"on": True}).status_code == 403
    assert user_a.put(f"{B}/rooms/{rid}/host-page", json={"page": 5}).json()["host_page"] == 5
    assert user_a.put(f"{B}/rooms/{rid}/host-page", json={"page": 0}).status_code == 422
    assert user_a.post(f"{B}/rooms/{rid}/group", json={"on": True}).json()["group_on"] is True
    p = user_b.get(f"{B}/rooms/{rid}/poll").json()
    assert p["state"]["host_page"] == 5 and p["state"]["group_on"] is True
    me = [m for m in p["presence"] if m["role"] == "member"][0]
    assert me["page"] == 1                                            # صفحه‌ی خودش دست‌نخورده
    assert user_b.patch(f"{B}/rooms/{rid}/me", json={"following": True}).json()["following"] is True


def test_host_page_needs_a_book(user_a):
    rid = mk(user_a)
    assert user_a.put(f"{B}/rooms/{rid}/host-page", json={"page": 2}).status_code == 409
    assert user_a.post(f"{B}/rooms/{rid}/group", json={"on": True}).status_code == 409


# ---------- polling ----------
def test_poll_cursor_resync_and_event_privacy(user_a, user_b, user_c):
    rid = mk(user_a)
    join(user_c, rid)
    first = user_c.get(f"{B}/rooms/{rid}/poll").json()
    assert first["events"] == [] and "state" in first and first["cursor"] > 0
    cur = first["cursor"]
    assert user_a.patch(f"{B}/rooms/{rid}", json={"join_policy": "request"}).status_code == 200
    assert user_b.post(f"{B}/rooms/{rid}/join", json={}).json()["status"] == "pending"
    user_a.post(f"{B}/rooms/{rid}/messages", json={"body": "سلام"})
    pc = user_c.get(f"{B}/rooms/{rid}/poll", params={"cursor": cur, "v": first["state"]["v"]}).json()
    kinds_c = [e["kind"] for e in pc["events"]]
    assert "chat" in kinds_c and "member.request" not in kinds_c       # عضو عادی درخواست عضویت را نمی‌بیند
    assert all(set(e["payload"]) <= {"id", "uid", "page", "on", "action"} for e in pc["events"])   # بدون متن/داده‌ی حساس
    pa = user_a.get(f"{B}/rooms/{rid}/poll", params={"cursor": cur, "v": first["state"]["v"]}).json()
    assert "member.request" in [e["kind"] for e in pa["events"]]
    assert pc["cursor"] > cur
    again = user_c.get(f"{B}/rooms/{rid}/poll", params={"cursor": pc["cursor"], "v": 0}).json()
    assert again["events"] == [] and again["cursor"] == pc["cursor"]
    assert user_c.get(f"{B}/rooms/{rid}/poll", params={"cursor": 10 ** 9}).json()["resync"] is True


def test_poll_requires_membership(user_a, user_b):
    rid = mk(user_a, visibility="private")
    assert user_b.get(f"{B}/rooms/{rid}/poll").status_code == 404
    assert hb(user_b, rid).status_code == 404


def test_server_time(user_a):
    assert user_a.get(f"{B}/time").json()["now_ms"] > 1_700_000_000_000


# ---------- تایمر گروهی ----------
def test_group_timer_host_controls_members_join(user_a, user_b):
    rid = mk(user_a)
    join(user_b, rid)
    body = {"action": "start", "focus_s": 300, "short_s": 60, "cycles": 2}
    assert user_b.post(f"{B}/rooms/{rid}/timer", json=body).status_code == 403
    t = user_a.post(f"{B}/rooms/{rid}/timer", json=body).json()["timer"]
    assert t["phase"] == "focus" and t["duration"] == 300 and t["left"] <= 300
    assert user_a.post(f"{B}/rooms/{rid}/timer", json=body).status_code == 409           # شروع دوباره
    assert user_b.patch(f"{B}/rooms/{rid}/me", json={"timer_joined": True}).status_code == 200
    hb(user_b, rid)
    pr = lambda: {m["user_id"]: m["timer"] for m in user_b.get(f"{B}/rooms/{rid}/poll").json()["presence"]}
    bid, aid = uid_of(user_a, rid, "member"), uid_of(user_a, rid)
    assert pr()[bid] == "reading" and pr()[aid] == "reading"
    # فاز با ساعت سرور جلو می‌رود (دست‌کاری ساعت مرورگر اثری ندارد)
    db_edit(lambda db: setattr(db.get(SSTimer, rid), "phase_started_at", utcnow() - timedelta(seconds=301)))
    assert user_b.get(f"{B}/rooms/{rid}/timer").json()["timer"]["phase"] == "short"
    assert pr()[bid] == "break"
    db_edit(lambda db: setattr(db.get(SSTimer, rid), "phase_started_at", utcnow() - timedelta(seconds=10_000)))
    assert user_b.get(f"{B}/rooms/{rid}/timer").json()["timer"]["phase"] == "done" and pr()[bid] == "done"
    user_a.post(f"{B}/rooms/{rid}/timer", json={"action": "reset"})
    assert pr()[bid] is None                                          # پایان جلسه‌ی گروهی


def test_timer_disabled_room(user_a, user_b):
    rid = mk(user_a, timer_enabled=False)
    join(user_b, rid)
    assert user_a.post(f"{B}/rooms/{rid}/timer", json={"action": "start"}).status_code == 403
    assert user_b.patch(f"{B}/rooms/{rid}/me", json={"timer_joined": True}).status_code == 403


# ---------- تایمر شخصی ----------
def test_personal_timer_logs_completed_focus_once(user_a):
    assert user_a.post(f"{B}/study/timer", json={"action": "start", "focus_s": 300, "cycles": 1}).json()["timer"]["phase"] == "focus"
    db_edit(lambda db: setattr(db.get(SSPersonalTimer, _me(user_a)), "phase_started_at", utcnow() - timedelta(seconds=301)))
    assert user_a.get(f"{B}/study/timer").json()["timer"]["phase"] == "done"
    assert user_a.get(f"{B}/study/timer").json()["timer"]["phase"] == "done"
    s = user_a.get(f"{B}/study/stats").json()
    assert s["minutes"] == 5 and s["sessions"] == 1 and s["history"][0]["source"] == "personal"   # دوبار ثبت نمی‌شود


def test_personal_timer_skip_logs_partial_only(user_a):
    user_a.post(f"{B}/study/timer", json={"action": "start", "focus_s": 600})
    db_edit(lambda db: setattr(db.get(SSPersonalTimer, _me(user_a)), "phase_started_at", utcnow() - timedelta(seconds=130)))
    t = user_a.post(f"{B}/study/timer", json={"action": "skip"}).json()["timer"]
    assert t["phase"] == "short"
    assert user_a.get(f"{B}/study/stats").json()["minutes"] == 2
    assert user_a.post(f"{B}/study/timer", json={"action": "bogus"}).status_code == 422
    assert user_a.post(f"{B}/study/timer", json={"action": "resume"}).status_code == 409


def _me(c):
    with SessionLocal() as db:
        return db.query(SSPersonalTimer).one().user_id


# ---------- نگاه زنده ----------
def test_live_peek_consent_flow_and_isolation(owner, user_a, user_b, user_c):
    rid = mk(user_a)
    join(user_b, rid); join(user_c, rid)
    html_book(owner, user_a, rid)
    aid, bid = uid_of(user_a, rid), uid_of(user_a, rid, "member")
    assert user_b.post(f"{B}/rooms/{rid}/live/watch", json={"user_id": aid}).status_code == 404       # رضایت نداده
    snap = {"file_id": user_a.get(f"{B}/rooms/{rid}").json()["room"]["book_id"], "h": "abc1", "vw": 390, "vh": 700, "sy": 10,
            "dh": 900, "html": "<div class=a>پاسخ</div><script>steal()</script><iframe src=x></iframe>"}
    assert user_a.put(f"{B}/rooms/{rid}/live/snap", json=snap).status_code == 403                     # خودش روشن نکرده
    assert user_a.patch(f"{B}/rooms/{rid}/me", json={"share_live": True}).status_code == 200
    assert user_a.put(f"{B}/rooms/{rid}/live/snap", json=snap).json()["stored"] is False              # کسی نمی‌بیند ⇒ ذخیره نمی‌شود
    assert user_b.post(f"{B}/rooms/{rid}/live/watch", json={"user_id": aid}).status_code == 200
    assert user_a.put(f"{B}/rooms/{rid}/live/snap", json=snap).json()["stored"] is True
    assert hb(user_a, rid).json()["watchers"] == ["T"]                                               # فرستنده از تماشاگر مطلع است
    meta = user_b.get(f"{B}/rooms/{rid}/live/{aid}").json()["snap"]
    assert meta["h"] == "abc1" and meta["sy"] == 10 and "html" not in meta
    v = user_b.get(f"{B}/rooms/{rid}/live/{aid}/view")
    assert v.status_code == 200 and "پاسخ" in v.text and "steal" not in v.text and "<iframe" not in v.text
    assert "sandbox" in v.headers["content-security-policy"] and "script-src" not in v.headers["content-security-policy"]
    assert user_c.get(f"{B}/rooms/{rid}/live/{aid}").status_code == 409                               # تماشاگر ثبت‌نشده
    assert user_c.get(f"{B}/rooms/{rid}/live/{aid}/view").status_code == 409
    # پس‌گرفتن رضایت = قطع فوری و پاک شدن عکس
    assert user_a.patch(f"{B}/rooms/{rid}/me", json={"share_live": False}).status_code == 200
    assert user_b.get(f"{B}/rooms/{rid}/live/{aid}").status_code == 404
    assert user_b.get(f"{B}/rooms/{rid}/live/{aid}/view").status_code == 404


def test_live_peek_blocked_by_room_and_site_switches(owner, user_a, user_b):
    rid = mk(user_a)
    join(user_b, rid)
    assert owner.patch(f"{B}/admin/settings", json={"peek_enabled": False}).status_code == 200
    assert user_a.patch(f"{B}/rooms/{rid}/me", json={"share_live": True}).status_code == 403
    assert owner.patch(f"{B}/admin/settings", json={"peek_enabled": True}).status_code == 200
    assert user_a.patch(f"{B}/rooms/{rid}", json={"allow_share_page": False}).status_code == 200
    assert user_a.patch(f"{B}/rooms/{rid}/me", json={"share_live": True}).status_code == 403
    assert user_b.post(f"{B}/rooms/{rid}/live/watch", json={"user_id": uid_of(user_a, rid)}).status_code == 403


def test_snapshot_requires_html_book_and_limits(owner, user_a):
    rid = mk(user_a)
    fid = upload(user_a, "a.pdf", PDF)
    user_a.put(f"{B}/rooms/{rid}/book", json={"file_id": fid})
    user_a.patch(f"{B}/rooms/{rid}/me", json={"share_live": True})
    base = {"file_id": fid, "h": "a", "html": "<p>x</p>"}
    assert user_a.put(f"{B}/rooms/{rid}/live/snap", json=base).status_code == 409                    # PDF snapshot ندارد
    assert user_a.put(f"{B}/rooms/{rid}/live/snap", json={**base, "h": "BAD HASH!"}).status_code == 422
    assert user_a.put(f"{B}/rooms/{rid}/live/snap", json={**base, "html": "a" * 700_001}).status_code == 422


# ---------- نتیجه‌ی تست ----------
def test_test_result_validated_and_visibility(owner, user_a, user_b):
    rid = mk(user_a)
    join(user_b, rid)
    fid = html_book(owner, user_a, rid)
    ok = user_b.post(f"{B}/rooms/{rid}/live/result", json={"file_id": fid, "correct": 7, "total": 9, "seconds": 120})
    assert ok.status_code == 201 and ok.json()["percent"] == 78                                      # درصد را سرور می‌سازد
    assert user_b.post(f"{B}/rooms/{rid}/live/result", json={"file_id": fid, "correct": 10, "total": 9}).status_code == 422
    assert user_b.post(f"{B}/rooms/{rid}/live/result", json={"file_id": fid + 99, "correct": 1, "total": 2}).status_code == 409
    assert len(user_b.get(f"{B}/rooms/{rid}/results").json()["results"]) == 1
    assert user_a.get(f"{B}/rooms/{rid}/results").json()["results"] == []                           # بدون رضایت دیده نمی‌شود
    user_b.patch(f"{B}/rooms/{rid}/me", json={"share_live": True})
    assert [r["percent"] for r in user_a.get(f"{B}/rooms/{rid}/results").json()["results"]] == [78]
    assert user_b.get(f"{B}/study/stats").json()["tests"] == {"count": 1, "avg_percent": 78}


# ---------- پل bridge.js ----------
def test_bridge_injected_only_when_requested_and_inside_sandbox(owner, user_a):
    owner.patch(f"{B}/admin/settings", json={"allow_html_upload": True})
    fid = upload(user_a, "t.html", HTML)
    url = user_a.post(f"{B}/library/files/{fid}/url").json()["url"]
    plain = user_a.get(url)
    assert "__ssBridge" not in plain.text
    br = user_a.get(url + "?bridge=1")
    assert br.status_code == 200 and "__ssBridge" in br.text
    assert br.text.index("<head>") < br.text.index("__ssBridge") < br.text.index("<body>")           # بعد از <head>، نه قبل از doctype
    csp = br.headers["content-security-policy"]
    assert "sandbox" in csp and "allow-same-origin" not in csp and "default-src 'none'" in csp


def test_delete_room_cleans_up(user_a, user_b):
    rid = mk(user_a)
    join(user_b, rid)
    hb(user_b, rid); shift_session(rid, uid_of(user_a, rid, "member"), 6)
    assert user_a.post(f"{B}/rooms/{rid}/delete", json={"confirm_title": "اتاق تست"}).status_code == 200
    assert user_b.get(f"{B}/study/stats").json()["minutes"] == 6      # سابقه‌ی مطالعه برای گزارش می‌ماند


def test_snapshot_sanitizer_strips_active_content():
    from app.modules.impl.study_space.peek import sanitize_snapshot as S
    o = S('<div class=a>سلام</div><script>alert(1)</script><iframe src=x></iframe><a href="javascript:alert(1)" onclick="x()">l</a>'
          '<img src=x onerror=alert(1)><style>@import url(http://e/x.css);.a{color:red}</style><p style="background:url(http://e/x)">t</p>')
    low = o.lower()
    assert "سلام" in o and "color:red" in o
    for bad in ("<script", "alert", "<iframe", "javascript", "onclick", "onerror", "@import", "http://e"):
        assert bad not in low, bad
    assert 'value="a"' in S('<input value="a" type=text>') and S("<p>x</p>") == "<p>x</p>"
