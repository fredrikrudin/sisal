# PostgreSQL: encrypted and verified connections

The web app refuses to connect without `sslmode=verify-full`. It also refuses anything older than TLS 1.3, and it checks `pg_stat_ssl` on start-up.

## Server (`postgresql.conf`)

```
ssl = on
ssl_cert_file = '/etc/postgresql/tls/server.crt'      # SAN must contain the host name the app uses
ssl_key_file  = '/etc/postgresql/tls/server.key'
ssl_ca_file   = '/etc/postgresql/tls/sisal-db-ca.crt' # CA that issued the app's client certificates
ssl_min_protocol_version = 'TLSv1.3'
password_encryption = 'scram-sha-256'
```

## Who may connect (`pg_hba.conf`)

```
# Only TLS, only with a client certificate whose CN is the login name
hostssl sisal  sisal_web_user   10.0.1.10/32  cert
hostssl sisal  sisal_web_admin  10.0.1.10/32  cert
# Everything else is refused, including plain-text connections
host    all    all              0.0.0.0/0     reject
host    all    all              ::/0          reject
```

## Logins

```sql
-- app_user and app_admin come from data_access_rights.sql and admin_accounts.sql
CREATE ROLE sisal_web_user  LOGIN IN ROLE app_user;    -- customer and user views
CREATE ROLE sisal_web_admin LOGIN IN ROLE app_admin;   -- admin and settings views
```

Neither login owns a table, so row-level security always applies. The admin login is only used from the admin host's code paths.

## Logging

For the [security log](../docs/SECURITY_LOG.md#what-must-be-logged-outside-sisal), in `postgresql.conf`:

```
log_destination = 'syslog'            # rsyslog sends it on to the log server
log_connections = on
log_disconnections = on
log_statement = 'ddl'                 # changes to tables, roles and rights
log_line_prefix = '%m [%p] user=%u db=%d host=%h '
log_timezone = 'UTC'
log_parameter_max_length_on_error = 0 # never values, which may be personal data
```

The owner of the tables and superusers can turn off the protection of the logs, so also log everything they do: `ALTER ROLE <owner> SET log_statement = 'all';`

## The app's environment (`/etc/sisal/web.env`)

```
SISAL_MODE=production
SISAL_PUBLIC_HOST=sisal.example.com
SISAL_ADMIN_HOST=admin.sisal.example.com
SISAL_PHONE_HOST=phone.admin.sisal.example.com
SISAL_REQUIRE_ADMIN_CLIENT_CERT=1
SISAL_DB_HOST=db1.sisal.internal
SISAL_DB_CA_FILE=/etc/sisal/db/sisal-db-ca.crt
SISAL_DB_CERT_FILE=/etc/sisal/db/sisal-web.crt
SISAL_DB_KEY_FILE=/etc/sisal/db/sisal-web.key
SISAL_DATA_KEY_BASE=/etc/sisal/keys/data-keys_central-1
SISAL_LOG_HOST=log1.example.internal
SISAL_LOG_CA_FILE=/etc/sisal/log/ca.crt
```

The test `tests/test_db_tls.py` runs these checks against a real server. Run it with `SISAL_TEST_PG_DIR=<folder with ca.crt, client.crt/key, clientadm.crt/key>`. It checks for TLS 1.3, that a wrong CA is refused, that a host name not in the certificate is refused, that a connection with no client certificate is refused, and that per-request settings never leak between requests.
