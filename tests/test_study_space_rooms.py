import pytest

B = "/api/m/study-space"


def mk(c, **kw):
    body = {"title": "اتاق تست", "visibility": "private", **kw}
    r = c.post(f"{B}/rooms", json=body)
    assert r.status_code == 201, r.text
    return r.json()["id"]


def ids(c, **params):
    q = "&".join(f"{k}={v}" for k, v in params.items())
    return [x["id"] for x in c.get(f"{B}/rooms?{q}").json()["rooms"]]


@pytest.fixture()
def user_c(new_client):
    c = new_client(); assert c.register("c@example.test").status_code == 201; return c


def test_private_room_is_invisible_to_outsiders(user_a, user_b):
    rid = mk(user_a)
    pub = mk(user_a, title="عمومی", visibility="public")
    assert rid in ids(user_a) and rid not in ids(user_b) and pub in ids(user_b)
    assert user_b.get(f"{B}/rooms/{rid}").status_code == 404
    assert user_b.get(f"{B}/rooms/999999").status_code == 404          # پاسخ یکسان با اتاق خصوصی
    assert user_b.get(f"{B}/rooms/{pub}").json()["member"] is False
    assert user_b.get(f"{B}/rooms/{rid}/members").status_code == 404
    assert user_b.get(f"{B}/rooms/{rid}/messages").status_code == 404
    assert rid not in ids(user_b, q="اتاق")


def test_unlisted_not_discoverable(user_a, user_b):
    rid = mk(user_a, visibility="unlisted")
    assert rid not in ids(user_b) and user_b.get(f"{B}/rooms/{rid}").status_code == 404


def test_public_join_password_capacity_and_request(user_a, user_b, user_c):
    rid = mk(user_a, visibility="public", password="secret1", max_members=2)
    assert user_b.post(f"{B}/rooms/{rid}/join", json={}).status_code == 403
    assert user_b.post(f"{B}/rooms/{rid}/join", json={"password": "secret1"}).json()["status"] == "active"
    assert user_c.post(f"{B}/rooms/{rid}/join", json={"password": "secret1"}).status_code == 409  # ظرفیت
    rq = mk(user_a, title="درخواستی", visibility="public", join_policy="request")
    assert user_b.post(f"{B}/rooms/{rq}/join", json={}).json()["status"] == "pending"
    assert user_b.get(f"{B}/rooms/{rq}/members").status_code == 404     # pending هنوز عضو نیست
    me_id = [m["user_id"] for m in user_a.get(f"{B}/rooms/{rq}/members").json()["members"]]
    pend = [m for m in user_a.get(f"{B}/rooms/{rq}/members").json()["members"] if m["status"] == "pending"]
    assert len(pend) == 1 and me_id
    assert user_a.post(f"{B}/rooms/{rq}/members/{pend[0]['user_id']}/approve").status_code == 200
    assert user_b.get(f"{B}/rooms/{rq}/members").status_code == 200


def test_invite_lifecycle(user_a, user_b, user_c):
    rid = mk(user_a)
    inv = user_a.post(f"{B}/rooms/{rid}/invites", json={"max_uses": 1}).json()
    tok = inv["token"]
    assert "token" not in user_a.get(f"{B}/rooms/{rid}/invites").json()["invites"][0]   # توکن خام دوباره نمایش داده نمی‌شود
    assert user_b.post(f"{B}/invites/peek", json={"token": tok}).json()["room_id"] == rid
    assert user_b.post(f"{B}/invites/join", json={"token": tok}).json()["status"] == "active"
    assert user_c.post(f"{B}/invites/join", json={"token": tok}).status_code == 404    # سقف استفاده
    assert user_b.post(f"{B}/invites/join", json={"token": "x" * 30}).status_code == 404


def test_revoke_regenerate_and_idor(user_a, user_b, user_c):
    r1, r2 = mk(user_a), mk(user_a, title="دیگر")
    i1 = user_a.post(f"{B}/rooms/{r1}/invites", json={}).json()
    assert user_a.delete(f"{B}/rooms/{r2}/invites/{i1['id']}").status_code == 404     # IDOR
    assert user_a.delete(f"{B}/rooms/{r1}/invites/{i1['id']}").status_code == 200
    assert user_b.post(f"{B}/invites/join", json={"token": i1["token"]}).status_code == 404
    i2 = user_a.post(f"{B}/rooms/{r1}/invites", json={}).json()
    i3 = user_a.post(f"{B}/rooms/{r1}/invites/regenerate", json={}).json()
    assert user_b.post(f"{B}/invites/join", json={"token": i2["token"]}).status_code == 404
    assert user_b.post(f"{B}/invites/join", json={"token": i3["token"]}).status_code == 200
    assert user_c.post(f"{B}/rooms/{r1}/invites", json={}).status_code == 404         # غیرعضو


def test_member_cannot_manage_and_kick_blocks_return(user_a, user_b):
    rid = mk(user_a, visibility="public")
    user_b.post(f"{B}/rooms/{rid}/join", json={})
    assert user_b.patch(f"{B}/rooms/{rid}", json={"title": "x"}).status_code == 403
    assert user_b.post(f"{B}/rooms/{rid}/invites", json={}).status_code == 403
    assert user_b.post(f"{B}/rooms/{rid}/close").status_code == 403
    bid = [m["user_id"] for m in user_a.get(f"{B}/rooms/{rid}/members").json()["members"] if m["role"] == "member"][0]
    assert user_b.post(f"{B}/rooms/{rid}/members/{bid}/kick").status_code == 403
    assert user_a.post(f"{B}/rooms/{rid}/members/{bid}/kick").status_code == 200
    assert user_b.get(f"{B}/rooms/{rid}/messages").status_code == 404
    assert user_b.post(f"{B}/rooms/{rid}/join", json={}).status_code == 403          # اخراج‌شده بازنمی‌گردد
    inv = user_a.post(f"{B}/rooms/{rid}/invites", json={}).json()
    assert user_b.post(f"{B}/invites/join", json={"token": inv["token"]}).status_code == 404
    assert user_a.post(f"{B}/rooms/{rid}/members/{bid}/unban").status_code == 200
    assert user_b.post(f"{B}/rooms/{rid}/join", json={}).status_code == 200


def test_invite_cannot_grant_admin(user_a, user_b):
    rid = mk(user_a)
    r = user_a.post(f"{B}/rooms/{rid}/invites", json={"role": "admin"})
    assert r.status_code == 422


def test_chat_rules(user_a, user_b):
    rid = mk(user_a, visibility="public")
    other = mk(user_a, title="دیگر")
    user_b.post(f"{B}/rooms/{rid}/join", json={})
    m = user_b.post(f"{B}/rooms/{rid}/messages", json={"body": "سلام"}).json()
    assert m["body"] == "سلام"
    assert user_a.post(f"{B}/rooms/{rid}/messages", json={"body": "پاسخ", "reply_to": m["id"]}).status_code == 201
    foreign = user_a.post(f"{B}/rooms/{other}/messages", json={"body": "x"}).json()
    assert user_a.post(f"{B}/rooms/{rid}/messages", json={"body": "y", "reply_to": foreign["id"]}).status_code == 422
    assert user_b.delete(f"{B}/rooms/{rid}/messages/{foreign['id']}").status_code == 404
    mine = user_a.get(f"{B}/rooms/{rid}/messages").json()["messages"][-1]
    assert user_b.delete(f"{B}/rooms/{rid}/messages/{mine['id']}").status_code == 403
    assert user_a.delete(f"{B}/rooms/{rid}/messages/{m['id']}").status_code == 200   # میزبان پیام دیگران را حذف می‌کند
    assert user_a.get(f"{B}/rooms/{rid}/messages").json()["messages"][0]["body"] == ""
    assert user_b.post(f"{B}/rooms/{rid}/messages/{mine['id']}/report", json={"reason": "اسپم"}).status_code == 201
    assert len(user_a.get(f"{B}/rooms/{rid}/reports").json()["reports"]) == 1
    assert user_b.get(f"{B}/rooms/{rid}/reports").status_code == 403
    assert user_a.patch(f"{B}/rooms/{rid}", json={"allow_chat": False}).status_code == 200
    assert user_b.post(f"{B}/rooms/{rid}/messages", json={"body": "z"}).status_code == 403


def test_transfer_close_delete(user_a, user_b):
    rid = mk(user_a, visibility="public")
    user_b.post(f"{B}/rooms/{rid}/join", json={})
    bid = [m["user_id"] for m in user_a.get(f"{B}/rooms/{rid}/members").json()["members"] if m["role"] == "member"][0]
    assert user_a.post(f"{B}/rooms/{rid}/leave").status_code == 409
    assert user_b.post(f"{B}/rooms/{rid}/transfer", json={"user_id": bid}).status_code == 403
    assert user_a.post(f"{B}/rooms/{rid}/transfer", json={"user_id": bid}).status_code == 200
    assert user_a.post(f"{B}/rooms/{rid}/delete", json={"confirm_title": "اتاق تست"}).status_code == 403   # دیگر مالک نیست
    assert user_b.post(f"{B}/rooms/{rid}/delete", json={"confirm_title": "غلط"}).status_code == 422
    assert user_b.post(f"{B}/rooms/{rid}/close").status_code == 200
    assert user_a.get(f"{B}/rooms/{rid}/messages").status_code == 409
    assert user_b.post(f"{B}/rooms/{rid}/delete", json={"confirm_title": "اتاق تست"}).status_code == 200


def test_global_settings_and_limits(owner, user_a):
    assert owner.patch(f"{B}/admin/settings", json={"public_rooms_enabled": False}).status_code == 200
    assert user_a.post(f"{B}/rooms", json={"title": "x", "visibility": "public"}).status_code == 403
    assert owner.patch(f"{B}/admin/settings", json={"user_can_create_rooms": False}).status_code == 200
    assert user_a.post(f"{B}/rooms", json={"title": "x"}).status_code == 403
