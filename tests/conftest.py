import os
import tempfile

os.environ.update(APP_ENV="test", SECRET_KEY="x" * 40, DATABASE_URL="sqlite+pysqlite://",
                  OWNER_EMAIL="owner@example.com", OWNER_PASSWORD="Owner-Pass-12345",
                  FILES_DIR=tempfile.mkdtemp(), RUN_MIGRATIONS="0")

import pytest
from fastapi.testclient import TestClient

from app.core import db as dbm
from app.core.security import reset_rate_limits
from app.files.storage import reset_storage
from app.main import create_app

PW = "Strong-Pass-123"


class Client:
    def __init__(self, app):
        self.c = TestClient(app)
        self.csrf = self.c.get("/api/auth/csrf").json()["csrf"]

    def req(self, method, url, csrf=True, **kw):
        h = kw.pop("headers", {})
        if csrf:
            h["x-csrf-token"] = self.csrf
        return self.c.request(method, url, headers=h, **kw)

    def get(self, url, **kw): return self.req("GET", url, **kw)
    def post(self, url, **kw): return self.req("POST", url, **kw)
    def patch(self, url, **kw): return self.req("PATCH", url, **kw)
    def put(self, url, **kw): return self.req("PUT", url, **kw)
    def delete(self, url, **kw): return self.req("DELETE", url, **kw)

    def login(self, email, pw):
        # Logout clears the session including CSRF; obtain a fresh pre-login token.
        self.csrf = self.c.get("/api/auth/csrf").json()["csrf"]
        r = self.post("/api/auth/login", json={"email": email, "password": pw})
        if r.status_code == 200:
            self.csrf = r.json()["csrf"]
        return r

    def register(self, email, pw=PW):
        r = self.post("/api/auth/register", json={"email": email, "name": "T", "password": pw})
        if r.status_code == 201:
            self.csrf = r.json()["csrf"]
        return r


@pytest.fixture()
def app():
    dbm.init_engine("sqlite+pysqlite://")
    reset_rate_limits()
    reset_storage()
    a = create_app()
    with TestClient(a):  # اجرای lifespan: create_all + seed + owner
        yield a


@pytest.fixture()
def new_client(app):
    return lambda: Client(app)


@pytest.fixture()
def owner(new_client):
    c = new_client()
    assert c.login("owner@example.com", "Owner-Pass-12345").status_code == 200
    return c


@pytest.fixture()
def user_a(new_client):
    c = new_client(); assert c.register("a@example.com").status_code == 201; return c


@pytest.fixture()
def user_b(new_client):
    c = new_client(); assert c.register("b@example.com").status_code == 201; return c
