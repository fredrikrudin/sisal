import os
import sys

import pyotp
import pytest

os.environ["SISAL_NO_AUTOAPP"] = "1"
sys.path.insert(0, os.path.dirname(__file__))

from fastapi.testclient import TestClient  # noqa: E402

from sisal_web.config import Settings  # noqa: E402
from sisal_web.main import create_app  # noqa: E402
from sisal_web.seed import DEMO  # noqa: E402

PUBLIC, ADMIN = "https://localhost", "https://admin.localhost"


@pytest.fixture
def app():
    return create_app(Settings())


def client(app, base):
    return TestClient(app, base_url=base, headers={"Origin": base, "Sec-Fetch-Site": "same-origin"})


@pytest.fixture
def pub(app):
    return client(app, PUBLIC)


@pytest.fixture
def adm(app):
    return client(app, ADMIN)


def code_for(username, app=None, offset=0):
    import time
    return pyotp.TOTP(DEMO[username][2]).at(time.time() + offset)


def sign_in(c, username, app=None):
    """Password + TOTP. Returns the CSRF token for the full session."""
    r = c.post("/api/auth/login", json={"username": username, "password": DEMO[username][1]})
    assert r.status_code == 200, r.text
    csrf = r.json()["csrf"]
    r = c.post("/api/auth/totp", json={"code": code_for(username)}, headers={"X-CSRF-Token": csrf})
    assert r.status_code == 200, r.text
    return c.get("/api/auth/me").json()
