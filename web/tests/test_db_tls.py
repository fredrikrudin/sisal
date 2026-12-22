"""Integration test against a real PostgreSQL with TLS. Skipped unless SISAL_TEST_PG_DIR points at
a folder with ca.crt, client.crt/key (CN=sisal_web_user), clientadm.crt/key (CN=sisal_web_admin),
and a server on localhost:5433 that only accepts hostssl + cert. See deploy/postgresql.md."""
import os
import shutil

import pytest

from sisal_web.config import Settings

D = os.environ.get("SISAL_TEST_PG_DIR")
pytestmark = pytest.mark.skipif(not D, reason="set SISAL_TEST_PG_DIR to run")


def _settings(**kw):
    """Settings for the test server. Keyword arguments replace single values."""
    base = dict(db_host="localhost", db_port=5433, db_ca_file=f"{D}/ca.crt",
                db_cert_file=f"{D}/client.crt", db_key_file=f"{D}/client.key")
    return Settings(**(base | kw))


def _db(s):
    """Database with the admin pool using the admin certificate."""
    from psycopg_pool import ConnectionPool
    from sisal_web import db as dbm
    d = dbm.Database.__new__(dbm.Database)
    d.portal = ConnectionPool(dbm.conninfo(s, s.db_user_portal), min_size=1, max_size=2, open=True)
    sa = _settings(db_cert_file=f"{D}/clientadm.crt", db_key_file=f"{D}/clientadm.key")
    d.admin = ConnectionPool(dbm.conninfo(sa, sa.db_user_admin), min_size=1, max_size=2, open=True)
    d._verify(d.portal)
    d._verify(d.admin)
    return d


def test_connection_is_tls13_and_verified():
    d = _db(_settings())
    with d.portal.connection() as c:
        ssl, version, cipher = c.execute("SELECT ssl, version, cipher FROM pg_stat_ssl WHERE pid = pg_backend_pid()").fetchone()
        assert ssl and version == "TLSv1.3" and cipher.startswith("TLS_")
        assert c.execute("SELECT current_user").fetchone()[0] == "sisal_web_user"
    with d.admin.connection() as c:
        assert c.execute("SELECT pg_has_role(current_user, 'app_admin', 'MEMBER')").fetchone()[0]
    d.close()


def test_request_context_never_leaks_between_requests():
    d = _db(_settings())
    with d.transaction(admin=False, actor_id=42) as c:
        assert c.execute("SELECT current_setting('app.actor_id')").fetchone()[0] == "42"
    with d.portal.connection() as c:     # same pooled connection, next request
        assert c.execute("SELECT current_setting('app.actor_id', true)").fetchone()[0] in (None, "")
    d.close()


def test_wrong_ca_is_refused(tmp_path):
    import psycopg
    from sisal_web.db import conninfo
    other = tmp_path / "other-ca.crt"
    os.system(f"openssl req -x509 -newkey ec -pkeyopt ec_paramgen_curve:P-256 -nodes -keyout {tmp_path}/k "
              f"-out {other} -days 1 -subj /CN=evil 2>/dev/null")
    with pytest.raises(psycopg.OperationalError):
        psycopg.connect(conninfo(_settings(db_ca_file=str(other)), "sisal_web_user"))


def test_host_name_must_match_certificate():
    import psycopg
    from sisal_web.db import conninfo
    with pytest.raises(psycopg.OperationalError):     # certificate says localhost, not 127.0.0.1
        psycopg.connect(conninfo(_settings(db_host="127.0.0.1"), "sisal_web_user"))


def test_no_client_certificate_is_refused(tmp_path):
    import psycopg
    from sisal_web.db import conninfo
    with pytest.raises(psycopg.OperationalError):
        psycopg.connect(conninfo(_settings(db_cert_file=None, db_key_file=None), "sisal_web_user"))
