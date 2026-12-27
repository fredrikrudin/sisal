#!/usr/bin/env bash
# SISAL: sets up the server @NODE@ for the site @SITE_TEXT@
#
# Made by the guide under Settings > Sites > Attach a server. Run it on the new server at the site, as root:
#
#     sudo bash sisal-site-@NODE@.sh
#
# It asks for the one-time code from the same page. The code is not in this file, and nothing else in it is secret: anyone who finds
# the file can do nothing with it. The server's private key is made on the server and never leaves it.
#
# What it does:
#   1. installs PostgreSQL and Python's venv, if they are missing, from the system's own packages
#   2. makes the user sisal-site and an empty database that only that user can open
#   3. puts the program in /opt/sisal-site and its settings in /etc/sisal/site
#   4. attaches the server to SISAL: tests itself and waits for the approval
#   5. starts the service sisal-site, which keeps the site up to date
#
# It can be run again: what is already done is kept. Works on Debian, Ubuntu, RHEL, Rocky and AlmaLinux with systemd.
#
# Options:
#   --ca FILE               root certificate of the address below, when this computer does not trust it already
#   --cert FILE --key FILE  client certificate for the address below, when SISAL asks for one
#   --wheels FOLDER         Python packages from a folder instead of the internet
#   --yes                   install system packages without asking
set -euo pipefail
umask 022

NODE=@NODE_Q@
SITE=@SITE_Q@
CENTRAL=@CENTRAL_Q@
ROOT_SHA256=@ROOT_Q@

APP=/opt/sisal-site
DIR=/etc/sisal/site
WHO=sisal-site
DB=sisal_site
CA='' CERT='' KEY='' WHEELS='' YES=''

say()  { printf '\n\033[1m%s\033[0m\n' "$*"; }
stop() { printf '\nSTOPPED: %s\n' "$*" >&2; exit 1; }

while [ $# -gt 0 ]; do
  case "$1" in
    --ca|--cert|--key|--wheels)
      [ $# -ge 2 ] && [ -e "$2" ] || stop "$1 needs a file or folder that exists"
      case "$1" in --ca) CA=$2 ;; --cert) CERT=$2 ;; --key) KEY=$2 ;; --wheels) WHEELS=$(realpath "$2") ;; esac
      shift 2 ;;
    --yes) YES=1; shift ;;
    *) stop "Unknown option $1. The start of this file says which there are" ;;
  esac
done
[ -z "$CERT$KEY" ] || { [ -n "$CERT" ] && [ -n "$KEY" ]; } || stop "--cert and --key belong together"
[ "$(id -u)" = 0 ] || stop "Run it as root: sudo bash $0"
[ "$(uname -s)" = Linux ] || stop "This works on Linux only"
if [ -f "$DIR/site.json" ] && ! grep -q "\"node\": \"$NODE\"" "$DIR/site.json"; then
  stop "This computer is already set up as another site server. See $DIR/site.json"
fi
cd /

say "$SITE, server $NODE, to $CENTRAL"

# ---------------------------------------------------------------- 1. packages
say "1. System packages"
python_ok() { python3 -c 'import sys, venv, ensurepip; sys.exit(sys.version_info < (3, 10))' 2>/dev/null; }
missing=()
if command -v apt-get >/dev/null; then
  command -v psql >/dev/null && [ -d /usr/lib/postgresql ] || missing+=(postgresql)
  python_ok || missing+=(python3 python3-venv)
  install=(env DEBIAN_FRONTEND=noninteractive apt-get install -y)
elif command -v dnf >/dev/null; then
  command -v postgres >/dev/null || [ -x /usr/bin/postgresql-setup ] || missing+=(postgresql-server)
  python_ok || missing+=(python3)
  install=(dnf install -y)
else
  stop "Neither apt-get nor dnf is here. Set the server up by hand, as web/docs/SITE_SERVER.md describes"
fi
if [ ${#missing[@]} -gt 0 ]; then
  if [ -z "$YES" ]; then
    read -r -p "Install ${missing[*]}? [y/N] " answer </dev/tty
    [[ "$answer" =~ ^[YyJj] ]] || stop "Nothing was installed"
  fi
  if [ "${install[0]}" = env ]; then apt-get update -q; fi
  "${install[@]}" "${missing[@]}"
fi
python_ok || stop "Python 3.10 or later is needed, and this computer has $(python3 --version 2>&1)"
SYSTEMD=''
if [ -d /run/systemd/system ]; then SYSTEMD=1; fi
if [ -n "$SYSTEMD" ]; then
  if [ -x /usr/bin/postgresql-setup ] && [ ! -e /var/lib/pgsql/data/PG_VERSION ]; then postgresql-setup --initdb; fi
  systemctl enable --now postgresql
  if [ "$(timedatectl show -p NTP --value 2>/dev/null)" != yes ]; then
    timedatectl set-ntp true 2>/dev/null || echo "NOTE: turn on time synchronisation (NTP). Doors and packages depend on the time"
  fi
fi
echo "Ready"

# ---------------------------------------------------------------- 2. user and database
say "2. The user $WHO and the database $DB"
id "$WHO" >/dev/null 2>&1 || useradd --system --user-group --no-create-home --home-dir "$APP" --shell "$(command -v nologin || echo /bin/false)" "$WHO"
as_pg()   { runuser -u postgres -- psql -X -q -v ON_ERROR_STOP=1 -d postgres -Atc "$1"; }
as_site() { runuser -u "$WHO" -- "$@"; }
for _ in 1 2 3 4 5 6 7 8 9 10; do as_pg 'SELECT 1' >/dev/null 2>&1 && break; sleep 1; done
as_pg 'SELECT 1' >/dev/null || stop "PostgreSQL does not answer on this computer"
[ -n "$(as_pg "SELECT 1 FROM pg_roles WHERE rolname = '$WHO'")" ] || as_pg "CREATE ROLE \"$WHO\" LOGIN"
[ -n "$(as_pg "SELECT 1 FROM pg_database WHERE datname = '$DB'")" ] || as_pg "CREATE DATABASE $DB OWNER \"$WHO\" TEMPLATE template0 ENCODING 'UTF8'"
as_pg "REVOKE ALL ON DATABASE $DB FROM PUBLIC"
# Roles that a script for the site database needs are made here
[ -n "$(as_pg "SELECT 1 FROM pg_roles WHERE rolname = 'site_web'")" ] || as_pg "CREATE ROLE site_web NOLOGIN"          # site_admin.sql
as_site psql -X -q -d "$DB" -Atc 'SELECT 1' >/dev/null || stop "$WHO cannot open $DB. PostgreSQL must allow local sign-in with peer (pg_hba.conf)"
echo "Ready"

# ---------------------------------------------------------------- 3. the program
say "3. The program in $APP"
install -d -m 755 -o root -g root "$APP" /etc/sisal
install -d -m 700 -o "$WHO" -g "$WHO" "$DIR"
# Written by root, so that the service cannot change its own code
put() { rm -f "$APP/$1"; cat > "$APP/$1"; chmod 644 "$APP/$1"; }
@FILES@
[ -x "$APP/venv/bin/python" ] || python3 -m venv "$APP/venv"
# The checksums are in the file, so a package that was changed on the way is refused
from=(); [ -z "$WHEELS" ] || from=(--no-index --find-links "$WHEELS")
"$APP/venv/bin/python" -m pip install --quiet --disable-pip-version-check --require-hashes --only-binary :all: "${from[@]}" -r "$APP/site_requirements.txt"
extra=()
if [ -n "$CA" ]; then install -m 644 "$CA" "$DIR/address-ca.crt"; extra+=(--ca "$DIR/address-ca.crt"); fi
if [ -n "$CERT" ]; then
  install -m 600 -o "$WHO" -g "$WHO" "$CERT" "$DIR/client.crt"
  install -m 600 -o "$WHO" -g "$WHO" "$KEY" "$DIR/client.key"
  extra+=(--cert "$DIR/client.crt" --key "$DIR/client.key")
fi
if [ -n "$SYSTEMD" ]; then
  cat > /etc/systemd/system/sisal-site.service <<'UNIT'
@UNIT@
UNIT
  systemctl daemon-reload
fi
echo "Ready"

# ---------------------------------------------------------------- 4. attach
say "4. Attach to SISAL"
if as_site "$APP/venv/bin/python" "$APP/sisal_site.py" status >/dev/null 2>&1 && as_site "$APP/venv/bin/python" "$APP/sisal_site.py" sync >/dev/null 2>&1; then
  echo "Already attached"
else
  as_site "$APP/venv/bin/python" "$APP/sisal_site.py" attach "$CENTRAL" "$NODE" --root "$ROOT_SHA256" --db "dbname=$DB" "${extra[@]}"
fi

# ---------------------------------------------------------------- 5. the service
say "5. The service"
if [ -n "$SYSTEMD" ]; then
  systemctl enable --quiet sisal-site
  systemctl restart sisal-site
  echo "sisal-site is running. See how it goes with: journalctl -u sisal-site"
else
  echo "There is no systemd here, so start it yourself, as $WHO: $APP/venv/bin/python $APP/sisal_site.py run"
fi
