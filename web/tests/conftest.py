"""Shared test helpers. Each test gets its own app with fresh demo data.

pub and adm are clients for the public and the admin host. They send the Origin a real browser would.
"""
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
    """The demo app with default settings."""
    return create_app(Settings())


def client(app, base):
    """A client for one host, sending the headers a browser sends."""
    return TestClient(app, base_url=base, headers={"Origin": base, "Sec-Fetch-Site": "same-origin"})


@pytest.fixture
def pub(app):
    """The public host (customer and user)."""
    return client(app, PUBLIC)


@pytest.fixture
def adm(app):
    """The admin host."""
    return client(app, ADMIN)


def code_for(username, app=None, offset=0):
    """The current TOTP code of a demo account. offset in seconds gives an earlier or later code."""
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
