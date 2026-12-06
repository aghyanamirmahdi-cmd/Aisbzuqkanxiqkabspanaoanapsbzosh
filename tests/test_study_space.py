from datetime import datetime, timedelta
from types import SimpleNamespace as N

from app.modules.impl.study_space import perms as P, settings as S, tokens as T

room = N(status="active", allow_chat=True, visibility="private", join_policy="open")
mem = lambda r, st="active", p=None: N(role=r, status=st, perms=p or {})
can = lambda a, m, **k: P.can(action=a, room=room, member=m, **k)


def test_member_and_banned():
    assert not can("read", None) and can("read", mem("member"))
    assert not can("read", mem("member", "kicked")) and not can("read", mem("member", "banned"))
    assert not can("read", mem("owner"), user_banned=True)


def test_admin_needs_owner_grant_and_owner_only_actions():
    assert not can("room.edit", mem("member")) and not can("room.edit", mem("admin"))
    assert can("room.edit", mem("admin", p={"room.edit": True})) and can("room.edit", mem("owner"))
    assert not can("room.transfer", mem("admin", p={"room.transfer": True}))
    assert not can("members.set_role", mem("admin", p={"members.set_role": True}))


def test_discovery_never_leaks_private_or_unlisted():
    assert not P.can_discover(room, None, False)
    assert not P.can_discover(N(status="active", visibility="unlisted", join_policy="open"), None, False)
    assert P.can_discover(N(status="active", visibility="public", join_policy="open"), None, False)


def test_invite_role_clamped_and_token_rules():
    assert P.clamp_role_from_invite("owner") == "member" and P.clamp_role_from_invite("admin") == "member"
    now = datetime(2026, 1, 1)
    raw = T.new_token(); h = T.hash_token(raw)
    assert h != raw and T.token_matches(raw, h) and not T.token_matches(raw + "x", h)
    inv = lambda **k: N(**{**dict(revoked=False, expires_at=None, max_uses=None, uses=0), **k})
    assert T.invite_usable(inv(), now)[0]
    assert not T.invite_usable(inv(revoked=True), now)[0]
    assert not T.invite_usable(inv(expires_at=now - timedelta(1)), now)[0]
    assert not T.invite_usable(inv(max_uses=1, uses=1), now)[0]


def test_settings_validation():
    for bad in ({"zzz": 1}, {"max_file_mb": "5"}, {"max_file_mb": 0}, {"report_policy": "x"}):
        try:
            S.validate_patch(bad); assert False
        except ValueError:
            pass


def test_api_me_and_admin_settings(owner, user_a):
    r = user_a.get("/api/m/study-space/me"); assert r.status_code == 200 and r.json()["can_create"] is True
    assert user_a.get("/api/m/study-space/admin/settings").status_code == 403
    assert user_a.patch("/api/m/study-space/admin/settings", json={"max_file_mb": 5}).status_code == 403
    assert owner.patch("/api/m/study-space/admin/settings", json={"max_file_mb": 5}).json()["max_file_mb"] == 5
    assert owner.patch("/api/m/study-space/admin/settings", json={"nope": 1}).status_code == 422
    assert user_a.get("/api/m/study-space/me").json()["settings"]["max_file_mb"] == 5
