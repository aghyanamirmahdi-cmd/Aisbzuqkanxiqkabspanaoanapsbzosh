def test_user_cannot_use_admin_api(user_a):
    for url in ("/api/admin/stats", "/api/admin/users", "/api/admin/logs/audit", "/api/admin/modules",
                "/api/admin/settings"):
        assert user_a.get(url).status_code == 403, url
    assert user_a.post("/api/admin/notifications", json={"title": "x"}).status_code == 403


def test_anonymous_gets_401(new_client):
    assert new_client().get("/api/admin/stats").status_code == 401
    assert new_client().get("/api/files").status_code == 401


def test_admin_page_hidden_from_users(user_a, owner):
    assert user_a.c.get("/admin").status_code == 404
    assert owner.c.get("/admin").status_code == 200


def test_owner_cannot_be_modified(owner):
    me = owner.get("/api/auth/me").json()["user"]["id"]
    assert owner.patch(f"/api/admin/users/{me}", json={"is_active": False}).status_code == 403


def test_paid_module_gating_and_grant(owner, user_a):
    # ماژول پولی بساز (پیاده‌سازی "tools" را پولی می‌کنیم)
    mods = {m["key"]: m for m in owner.get("/api/admin/modules").json()}
    assert owner.patch(f"/api/admin/modules/{mods['tools']['id']}", json={"is_paid": True, "is_active": True}).status_code == 200
    r = user_a.post("/api/m/tools/text", json={"op": "stats", "text": "سلام دنیا"})
    assert r.status_code == 402
    uid = user_a.get("/api/auth/me").json()["user"]["id"]
    assert owner.post(f"/api/admin/users/{uid}/grants", json={"module_key": "tools", "days": 5}).status_code == 201
    r = user_a.post("/api/m/tools/text", json={"op": "stats", "text": "سلام دنیا"})
    assert r.status_code == 200 and r.json()["words"] == 2


def test_subscription_unlocks_module(owner, user_a):
    mods = {m["key"]: m for m in owner.get("/api/admin/modules").json()}
    owner.patch(f"/api/admin/modules/{mods['study']['id']}", json={"is_paid": True})
    assert user_a.get("/api/m/study/cards").status_code == 402
    assert owner.post("/api/admin/plans", json={"key": "pro", "name": "Pro", "interval": "month", "price": 100,
                                                "module_keys": ["study"]}).status_code == 201
    uid = user_a.get("/api/auth/me").json()["user"]["id"]
    assert owner.post(f"/api/admin/users/{uid}/subscription", json={"plan_key": "pro"}).status_code == 201
    assert user_a.get("/api/m/study/cards").status_code == 200


def test_unimplemented_module_cannot_be_activated(owner):
    r = owner.post("/api/admin/modules", json={"key": "cinema", "name": "سینما", "is_active": True})
    assert r.status_code == 400
    assert owner.post("/api/admin/modules", json={"key": "cinema", "name": "سینما"}).status_code == 201


def test_checkout_without_gateway_is_501(owner, user_a):
    owner.post("/api/admin/plans", json={"key": "pro", "name": "Pro", "interval": "month", "price": 100})
    assert user_a.post("/api/subscriptions/checkout", json={"plan_key": "pro"}).status_code == 501
