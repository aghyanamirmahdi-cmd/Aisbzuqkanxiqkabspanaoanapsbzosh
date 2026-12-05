from tests.conftest import PW


def test_register_login_logout(new_client):
    c = new_client()
    assert c.register("x@example.test").status_code == 201
    assert c.get("/api/auth/me").json()["user"]["role"] == "user"
    c.post("/api/auth/logout")
    assert c.get("/api/auth/me").status_code == 401
    assert c.login("x@example.test", PW).status_code == 200
    assert c.login("x@example.test", "wrong-Pass-1").status_code == 401


def test_weak_password_rejected(new_client):
    assert new_client().register("w@example.test", "short").status_code == 422


def test_csrf_required(new_client):
    c = new_client()
    r = c.post("/api/auth/register", csrf=False, json={"email": "c@example.test", "name": "T", "password": PW})
    assert r.status_code == 403


def test_login_rate_limit(new_client):
    c = new_client()
    codes = [c.login("nobody@example.test", "Whatever-123").status_code for _ in range(10)]
    assert 429 in codes


def test_blocked_user_loses_session(owner, user_a):
    uid = user_a.get("/api/auth/me").json()["user"]["id"]
    assert owner.patch(f"/api/admin/users/{uid}", json={"is_active": False}).status_code == 200
    assert user_a.get("/api/auth/me").status_code == 401
