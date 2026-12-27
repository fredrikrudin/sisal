"""Settings of the site's admin site, read once from the environment. It refuses to start with weak ones."""
from __future__ import annotations

import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Settings:
    """Frozen, so nothing can change them while the app runs. SISAL_TRUSTED_PROXIES and the names used in
    security.client_ip() are the same as for the central web app."""
    host: str = "site.localhost"             # the name in the browser. A passkey belongs to it, so it cannot be changed later
    scheme: str = "https"                    # http only for a demo on localhost
    port: int = 443                          # the port the browser sees
    database: str = "dbname=sisal_site"      # libpq connection string of a login that is a member of site_web
    trusted_proxies: tuple[str, ...] = ("127.0.0.1", "::1")
    require_client_cert: bool = True         # nginx verifies a smartcard or device certificate first
    idle_minutes: int = 10
    max_hours: int = 4                       # both as for admins in central

    @classmethod
    def from_env(cls) -> "Settings":
        """Values that are not set keep their defaults."""
        e = os.environ.get
        return cls(host=e("SISAL_SITE_HOST", cls.host).lower(), scheme=e("SISAL_SCHEME", cls.scheme), port=int(e("SISAL_PORT", "443")),
                   database=e("SISAL_SITE_DATABASE", cls.database),
                   trusted_proxies=tuple(p.strip() for p in e("SISAL_TRUSTED_PROXIES", "127.0.0.1,::1").split(",") if p.strip()),
                   require_client_cert=e("SISAL_REQUIRE_ADMIN_CLIENT_CERT", "1").strip().lower() not in ("0", "false", "no", "off"))

    @property
    def origin(self) -> str:
        """What a browser on this site sends as Origin."""
        default = {"https": 443, "http": 80}[self.scheme]
        return f"{self.scheme}://{self.host}" + ("" if self.port == default else f":{self.port}")

    def check(self) -> None:
        """Raises RuntimeError for settings that would weaken the site."""
        from psycopg.conninfo import conninfo_to_dict
        local = self.host == "localhost" or self.host.endswith(".localhost")
        if self.scheme != "https" and not local:
            raise RuntimeError("Plain http is only allowed on localhost")
        if not self.require_client_cert and not local:
            raise RuntimeError("SISAL_REQUIRE_ADMIN_CLIENT_CERT can only be off on localhost")
        db = conninfo_to_dict(self.database)
        where = db.get("host") or os.environ.get("PGHOST") or "/"
        if not where.startswith("/") and where not in ("localhost", "127.0.0.1", "::1") and db.get("sslmode") != "verify-full":
            raise RuntimeError("A database on another computer needs sslmode=verify-full")
