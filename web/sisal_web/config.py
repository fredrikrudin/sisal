"""Settings, read once from the environment.

Every security-relevant value has a safe default, and the app refuses to start in
production mode when a value would weaken it (see Settings.check()).
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field


def _env(name: str, default: str | None = None) -> str | None:
    """One environment variable, or the default."""
    return os.environ.get(name, default)


def _bool(name: str, default: bool = False) -> bool:
    """1, true, yes and on mean true; anything else that is set means false."""
    v = os.environ.get(name)
    return default if v is None else v.strip().lower() in ("1", "true", "yes", "on")


@dataclass(frozen=True)
class Settings:
    """All settings. Frozen, so nothing can change them while the app runs."""
    mode: str = "demo"                      # demo = in-memory sample data, production = PostgreSQL
    public_host: str = "localhost"          # customer and user views
    admin_host: str = "admin.localhost"     # admin and setup/settings views, internal network only
    phone_host: str | None = None           # only the page where a phone approves a quick login. No client certificate. None = the admin host
    rp_name: str = "SISAL Secure Identity System Authentication and Logon"
    scheme: str = "https"                   # http only for local development on localhost
    port: int = 443                         # the port the browser sees

    # Sessions
    user_idle_minutes: int = 15
    user_max_hours: int = 8
    admin_idle_minutes: int = 10
    admin_max_hours: int = 4                # same as open_admin_session() in admin_accounts.sql
    emergency_max_hours: int = 1

    # Reverse proxy. Only these addresses may set X-Forwarded-* and the client-certificate headers.
    trusted_proxies: tuple[str, ...] = ("127.0.0.1", "::1")
    require_admin_client_cert: bool = False  # nginx verifies a smartcard/client certificate first. Production needs it

    # Database (production mode). sslmode is forced to verify-full.
    db_host: str = "localhost"
    db_port: int = 5432
    db_name: str = "sisal"
    db_user_portal: str = "sisal_web_user"    # member of app_user
    db_user_admin: str = "sisal_web_admin"    # member of app_admin
    db_user_backup: str = "sisal_backup"      # member of app_backup; used only by backup_db.py, never by the web app
    db_password_file: str | None = None       # optional; client certificates are preferred
    db_ca_file: str | None = None
    db_cert_file: str | None = None
    db_key_file: str | None = None

    # Field encryption, compatible with sisal_keys.py: the data-keys certificate and its
    # encrypted private key unwrap the data keys stored in crypto_key.wrapped_key.
    data_key_base: str | None = None          # e.g. /etc/sisal/keys/data-keys_central-1 (.key + .crt)

    # A copy of the security log on another server: syslog over TLS. Set here and never in the web pages, so that a
    # hijacked admin account cannot turn it off.
    log_host: str | None = None
    log_port: int = 6514
    log_ca_file: str | None = None            # empty = the system's own list of CAs
    log_cert_file: str | None = None          # when the log server asks for a client certificate
    log_key_file: str | None = None

    # Signing packages for the site servers (site_link.py): this server's name, the certificate and key that `sisal_keys.py issue`
    # made for it, and the root certificate. The passphrase is in SISAL_KEY_PASS. The demo makes its own when these are empty.
    node: str = "central-1"
    package_key_base: str | None = None       # e.g. /etc/sisal/keys/package-signing_central-1 (.key + .crt)
    package_root_file: str | None = None      # e.g. /etc/sisal/keys/root.crt

    # Signed releases (integrity.py): the public key, and the folder with release.json and its signature. tools/sisal_release.py
    # sets both. Here and never in the web pages, for the same reason as above.
    release_key_file: str | None = None
    release_dir: str | None = None
    # Backups. The folder is set here and never in the web pages, so that nobody can point it at other files or collect the
    # backups somewhere else. A restore file fills an empty server when it starts; the key file holds the recovery key.
    backup_dir: str | None = None
    backup_key_file: str | None = None        # only for backup_db.py: the public key and the signing key
    restore_file: str | None = None
    restore_key_file: str | None = None

    login_attempts_per_15min: int = 10

    @classmethod
    def from_env(cls) -> "Settings":
        """Read SISAL_* from the environment. Values that are not set keep their defaults."""
        return cls(
            mode=_env("SISAL_MODE", "demo"),
            public_host=_env("SISAL_PUBLIC_HOST", cls.public_host),
            admin_host=_env("SISAL_ADMIN_HOST", cls.admin_host),
            phone_host=_env("SISAL_PHONE_HOST") or None,
            scheme=_env("SISAL_SCHEME", "https"),
            port=int(_env("SISAL_PORT", "443")),
            trusted_proxies=tuple(p.strip() for p in _env("SISAL_TRUSTED_PROXIES", "127.0.0.1,::1").split(",") if p.strip()),
            require_admin_client_cert=_bool("SISAL_REQUIRE_ADMIN_CLIENT_CERT"),
            db_host=_env("SISAL_DB_HOST", "localhost"),
            db_port=int(_env("SISAL_DB_PORT", "5432")),
            db_name=_env("SISAL_DB_NAME", "sisal"),
            db_user_portal=_env("SISAL_DB_USER_PORTAL", cls.db_user_portal),
            db_user_admin=_env("SISAL_DB_USER_ADMIN", cls.db_user_admin),
            db_user_backup=_env("SISAL_DB_USER_BACKUP", cls.db_user_backup),
            db_password_file=_env("SISAL_DB_PASSWORD_FILE"),
            db_ca_file=_env("SISAL_DB_CA_FILE"),
            db_cert_file=_env("SISAL_DB_CERT_FILE"),
            db_key_file=_env("SISAL_DB_KEY_FILE"),
            data_key_base=_env("SISAL_DATA_KEY_BASE"),
            log_host=_env("SISAL_LOG_HOST"),
            log_port=int(_env("SISAL_LOG_PORT", "6514")),
            log_ca_file=_env("SISAL_LOG_CA_FILE"),
            log_cert_file=_env("SISAL_LOG_CERT_FILE"),
            log_key_file=_env("SISAL_LOG_KEY_FILE"),
            node=_env("SISAL_NODE", cls.node),
            package_key_base=_env("SISAL_PACKAGE_KEY_BASE"),
            package_root_file=_env("SISAL_PACKAGE_ROOT_FILE"),
            release_key_file=_env("SISAL_RELEASE_KEY_FILE"),
            release_dir=_env("SISAL_RELEASE_DIR"),
            backup_dir=_env("SISAL_BACKUP_DIR"),
            backup_key_file=_env("SISAL_BACKUP_KEY_FILE"),
            restore_file=_env("SISAL_RESTORE_FILE"),
            restore_key_file=_env("SISAL_RESTORE_KEY_FILE"),
        )

    def origin(self, host: str) -> str:
        """The exact origin a browser sends for this host. The port is left out when it is the default."""
        default = {"https": 443, "http": 80}[self.scheme]
        return f"{self.scheme}://{host}" + ("" if self.port == default else f":{self.port}")

    def check(self) -> None:
        """Refuse to run production with weak settings."""
        if self.mode not in ("demo", "production"):
            raise RuntimeError("SISAL_MODE must be demo or production")
        if self.public_host == self.admin_host:
            raise RuntimeError("Admin and public views must use different host names")
        if self.phone_host and (not self.phone_host.endswith("." + self.admin_host) or self.phone_host == self.public_host):
            raise RuntimeError("SISAL_PHONE_HOST must be a name under SISAL_ADMIN_HOST, such as phone.<admin host>, or the admin passkeys do not work there")
        if self.scheme != "https" and not all(h == "localhost" or h.endswith(".localhost")
                                              for h in (self.public_host, self.admin_host, self.phone_host or "localhost")):
            raise RuntimeError("Plain http is only allowed on localhost")
        if bool(self.restore_file) != bool(self.restore_key_file):
            raise RuntimeError("SISAL_RESTORE_FILE and SISAL_RESTORE_KEY_FILE belong together")
        if bool(self.package_key_base) != bool(self.package_root_file):
            raise RuntimeError("SISAL_PACKAGE_KEY_BASE and SISAL_PACKAGE_ROOT_FILE belong together")
        if self.mode == "production":
            if self.scheme != "https":
                raise RuntimeError("Production must use https")
            missing = [n for n, v in (("SISAL_DB_CA_FILE", self.db_ca_file),
                                      ("SISAL_DATA_KEY_BASE", self.data_key_base)) if not v]
            if missing:
                raise RuntimeError("Production needs " + ", ".join(missing))
            if not (self.db_cert_file and self.db_key_file) and not self.db_password_file:
                raise RuntimeError("Production needs a database client certificate (preferred) or a password file")
            if not self.require_admin_client_cert:
                raise RuntimeError("Production needs SISAL_REQUIRE_ADMIN_CLIENT_CERT=1, and nginx must check the certificates (deploy/nginx/sisal.conf)")
