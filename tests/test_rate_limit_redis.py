"""محدودساز: مسیر Redis (با کلاینت جعلی) و fallback به حافظه."""
import pytest
from fastapi import HTTPException

from app.core import security


class FakeRedis:
    def __init__(self):
        self.d, self.ttl = {}, {}

    def incr(self, k):
        self.d[k] = self.d.get(k, 0) + 1
        return self.d[k]

    def expire(self, k, s):
        self.ttl[k] = s


class BrokenRedis:
    def incr(self, k):
        raise ConnectionError("down")


@pytest.fixture(autouse=True)
def _reset():
    security.reset_rate_limits()
    yield
    security._redis, security._redis_checked = None, False
    security.reset_rate_limits()


def _use(client):
    security._redis, security._redis_checked = client, True


def test_redis_counter_limits_and_sets_ttl():
    r = FakeRedis(); _use(r)
    for _ in range(3):
        security.rate_limit("k", 3, 60)
    with pytest.raises(HTTPException) as e:
        security.rate_limit("k", 3, 60)
    assert e.value.status_code == 429 and r.ttl["rl:k"] == 60


def test_redis_failure_falls_back_to_memory():
    _use(BrokenRedis())
    security.rate_limit("m", 1, 60)
    with pytest.raises(HTTPException):
        security.rate_limit("m", 1, 60)


def test_no_redis_url_uses_memory(monkeypatch):
    monkeypatch.delenv("REDIS_URL", raising=False)
    security._redis, security._redis_checked = None, False
    security.rate_limit("x", 1, 60)
    with pytest.raises(HTTPException):
        security.rate_limit("x", 1, 60)
