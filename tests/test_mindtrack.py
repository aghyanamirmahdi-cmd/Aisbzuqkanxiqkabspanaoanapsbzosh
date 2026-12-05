import pytest

STATE = {"profile": {"name": "t"}, "courses": [], "sessions": [], "plan": []}
URL = "/api/m/mindtrack/state"


def test_requires_login(new_client):
    assert new_client().get(URL).status_code == 401


def test_first_load_empty_then_save(user_a):
    assert user_a.get(URL).json() == {"rev": 0, "data": None}
    r = user_a.put(URL, json={"rev": 0, "data": STATE})
    assert r.status_code == 200 and r.json() == {"rev": 1}
    assert user_a.get(URL).json() == {"rev": 1, "data": STATE}
    assert user_a.put(URL, json={"rev": 1, "data": {**STATE, "courses": [{"id": "c1"}]}}).json() == {"rev": 2}


def test_isolated_between_users(user_a, user_b):
    user_a.put(URL, json={"rev": 0, "data": {**STATE, "courses": [{"id": "secret"}]}})
    assert user_b.get(URL).json() == {"rev": 0, "data": None}
    # کاربر ب با rev=0 سند خودش را می‌سازد و سند الف دست‌نخورده می‌ماند
    assert user_b.put(URL, json={"rev": 0, "data": STATE}).status_code == 200
    assert user_a.get(URL).json()["data"]["courses"] == [{"id": "secret"}]


def test_stale_revision_conflicts(user_a):
    user_a.put(URL, json={"rev": 0, "data": STATE})
    assert user_a.put(URL, json={"rev": 1, "data": STATE}).status_code == 200      # دستگاه ۱
    assert user_a.put(URL, json={"rev": 1, "data": STATE}).status_code == 409      # دستگاه ۲ با نسخهٔ کهنه
    assert user_a.put(URL, json={"rev": 0, "data": STATE}).status_code == 409      # ساخت دوباره روی سند موجود


def test_missing_row_with_nonzero_rev_conflicts(user_a):
    assert user_a.put(URL, json={"rev": 5, "data": STATE}).status_code == 409


@pytest.mark.parametrize("bad", [{}, {"profile": []}, {"profile": {}, "courses": {}}, {"profile": {}, "sessions": "x"}])
def test_invalid_shape_rejected(user_a, bad):
    assert user_a.put(URL, json={"rev": 0, "data": bad}).status_code == 422


def test_size_limit(user_a):
    big = {**STATE, "sessions": [{"n": "x" * 1000}] * 2500}   # ~2.5MB
    assert user_a.put(URL, json={"rev": 0, "data": big}).status_code == 413


def test_csrf_required(user_a):
    assert user_a.put(URL, json={"rev": 0, "data": STATE}, csrf=False).status_code == 403


def test_module_disabled_blocks_access(owner, user_a):
    mid = next(m["id"] for m in owner.get("/api/admin/modules").json() if m["key"] == "mindtrack")
    assert owner.patch(f"/api/admin/modules/{mid}", json={"is_active": False}).status_code == 200
    assert user_a.get(URL).status_code in (403, 404)
