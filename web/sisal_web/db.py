"""PostgreSQL connections. Every call to the database is encrypted and the server is verified.

- sslmode=verify-full: TLS is required and the server certificate must match the host name
  and chain to the SISAL CA. A man in the middle, or a downgrade to plain text, fails.
- ssl_min_protocol_version=TLSv1.3.
- The app logs in with a client certificate (pg_hba: hostssl ... cert). If a password is used
  instead, channel_binding=require ties the SCRAM login to this TLS connection.
- Two logins: one for the customer/user views (member of app_user) and one for admin and
  settings (member of app_admin). Neither owns any table, so row-level security always applies.
- Each request runs in one transaction that first sets app.actor_id and, for admins,
  app.admin_session. These are SET LOCAL, so they can never leak to the next request on the
  same pooled connection.
"""
from __future__ import annotations

from contextlib import contextmanager
from typing import Iterator

from .config import Settings


def conninfo(s: Settings, user: str) -> str:
    """The connection string for one login. Raises RuntimeError without a CA file: the server must be verified."""
    if not s.db_ca_file:
        raise RuntimeError("SISAL_DB_CA_FILE is required: the database server must be verified")
    parts = {
        "host": s.db_host, "port": str(s.db_port), "dbname": s.db_name, "user": user,
        "sslmode": "verify-full", "sslrootcert": s.db_ca_file,
        "ssl_min_protocol_version": "TLSv1.3",
        "application_name": "sisal-web",
        "connect_timeout": "5",
        "options": "-c statement_timeout=5000 -c idle_in_transaction_session_timeout=10000",
    }
    if s.db_cert_file and s.db_key_file:
        parts |= {"sslcert": s.db_cert_file, "sslkey": s.db_key_file}
    if s.db_password_file:
        with open(s.db_password_file, encoding="utf-8") as f:
            parts["password"] = f.read().strip()
        parts["channel_binding"] = "require"
    from psycopg.conninfo import make_conninfo
    return make_conninfo(**parts)


class Database:
    """Two connection pools, one per login. Used in production mode only."""
    def __init__(self, s: Settings):
        """Open both pools and check that they use TLS 1.3. Raises if they do not, so the app does not start."""
        from psycopg_pool import ConnectionPool
        self.portal = ConnectionPool(conninfo(s, s.db_user_portal), min_size=1, max_size=10, open=True,
                                     check=ConnectionPool.check_connection)
        self.admin = ConnectionPool(conninfo(s, s.db_user_admin), min_size=1, max_size=5, open=True,
                                    check=ConnectionPool.check_connection)
        self._verify(self.portal)
        self._verify(self.admin)

    @staticmethod
    def _verify(pool) -> None:
        """Belt and braces: ask the server whether this very connection is encrypted."""
        with pool.connection() as c:
            row = c.execute("SELECT ssl, version FROM pg_stat_ssl WHERE pid = pg_backend_pid()").fetchone()
            if not row or not row[0] or row[1] != "TLSv1.3":
                raise RuntimeError("The database connection is not TLS 1.3")

    @contextmanager
    def transaction(self, *, admin: bool, actor_id: int, admin_session: str | None = None) -> Iterator:
        """One transaction as this actor. Every database call for a request belongs inside it.

        admin chooses the login. admin_session is the token from open_admin_session(); without it the database gives
        no admin rights. Both settings end with the transaction.
        """
        pool = self.admin if admin else self.portal
        with pool.connection() as c, c.transaction():
            c.execute("SELECT set_config('app.actor_id', %s, true), set_config('app.admin_session', %s, true)",
                      (str(actor_id), admin_session or ""))
            yield c

    def open_admin_session(self, actor_id: int, account_id: int, method: str, factors: list[int],
                           reason: str | None) -> str:
        """open_admin_session() in admin_accounts.sql refuses fewer than two factors."""
        with self.admin.connection() as c, c.transaction():
            c.execute("SELECT set_config('app.actor_id', %s, true)", (str(actor_id),))
            return str(c.execute("SELECT open_admin_session(%s, %s, %s::smallint[], %s)",
                                 (account_id, method, factors, reason)).fetchone()[0])

    def open_emergency_session(self, actor_id: int, account_id: int, keys: list[bytes], reason: str) -> str:
        """open_emergency_session() in emergency_account.sql checks that the two keys are a confirmed pair."""
        with self.admin.connection() as c, c.transaction():
            c.execute("SELECT set_config('app.actor_id', %s, true)", (str(actor_id),))
            return str(c.execute("SELECT open_emergency_session(%s, %s, %s, %s)", (account_id, *keys, reason)).fetchone()[0])

    def end_admin_session(self, actor_id: int, token: str) -> None:
        """Close the admin session in the database at sign-out."""
        with self.transaction(admin=True, actor_id=actor_id, admin_session=token) as c:
            c.execute("SELECT end_admin_session()")

    def close(self) -> None:
        """Close both pools."""
        self.portal.close()
        self.admin.close()
