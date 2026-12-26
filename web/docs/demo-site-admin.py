"""Starts the whole chain on one computer, to try the admin site of a site server: the SISAL demo, the real program from
tools/sisal_site.py with a real PostgreSQL database, and the site's own admin pages (sisal_siteadmin). See SITE_ADMIN.md.

    pip install -r web/requirements.txt
    (cd web/frontend && npm ci && npm run build)
    PGHOST=127.0.0.1 PGUSER=postgres python web/docs/demo-site-admin.py

The PostgreSQL user must be allowed to create databases and roles, and to sign in without a password: use a server that holds nothing
else. The database sisal_demo_site is made again every time. Everything is sample data, and the site is Site South.

    http://admin.localhost:8000     central SISAL. The codes for the first sign-in are in web/README.md
    http://site.localhost:8100      the site. The codes are written on the screen

Then it takes commands, one per line:

    offline     central stops, and the site believes that it has been without contact for 40 minutes
    online      central answers again, and the site syncs
    door <card number or name of a person> <door>     holds a card to a door, for example: door V-S01 B1 reception
    quit
"""
from __future__ import annotations

import os
import sys
import tempfile
import threading
import time
from pathlib import Path

WEB = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(WEB), str(WEB.parent / "tools")]
os.environ["SISAL_NO_AUTOAPP"] = "1"
os.environ["SISAL_SERVE_STATIC"] = str(WEB / "frontend" / "dist")

import psycopg  # noqa: E402
import sisal_site  # noqa: E402
import uvicorn  # noqa: E402

from sisal_siteadmin.code import code_hash, new_code  # noqa: E402
from sisal_siteadmin.config import Settings as LocalSettings  # noqa: E402
from sisal_siteadmin.main import app as local_app  # noqa: E402
from sisal_web.config import Settings  # noqa: E402
from sisal_web.main import create_app  # noqa: E402

DB, LOGIN, SITE = "sisal_demo_site", "sisal_demo_siteadmin", "Site South"


class Server(uvicorn.Server):
    """One web server in a thread of its own."""

    def __init__(self, app, port: int):
        super().__init__(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning", proxy_headers=False, access_log=False, timeout_graceful_shutdown=1))
        self.thread = threading.Thread(target=self.run, daemon=True)
        self.thread.start()
        while not self.started:
            if not self.thread.is_alive():
                sys.exit(f"Port {port} is in use")
            time.sleep(0.05)

    def stop(self) -> None:
        self.should_exit = True
        self.thread.join(10)


def empty_database() -> None:
    """The site's database, and a login for the pages with no more rights than they need."""
    with psycopg.connect("dbname=postgres", autocommit=True) as c:
        c.execute(f"DROP DATABASE IF EXISTS {DB} WITH (FORCE)")
        c.execute(f"CREATE DATABASE {DB} TEMPLATE template0 ENCODING 'UTF8'")
        if not c.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (LOGIN,)).fetchone():
            c.execute(f"CREATE ROLE {LOGIN} LOGIN")


class Central:
    """The demo, which can be stopped and started without losing what it has in memory."""

    def __init__(self):
        self.app = create_app(Settings(scheme="http", port=8000))
        self.repo, self.server = self.app.state.repo, None
        self.up()
        # The sample data gives the site a pretend server. Here it gets a real one
        self.app.state.pretend.pop("demo-south-1", None)
        s = next(s for s in self.repo.sites if s["name"] == SITE)
        s.update(node=None, public_key=None, contact=None)
        s.pop("contact")

    def up(self) -> None:
        """Answer again."""
        self.server = Server(self.app, 8000)

    def down(self) -> None:
        """Stop answering."""
        self.server.stop()


def attach(central: Central, folder: str) -> sisal_site.Site:
    """What the wizard does, with the two admins played by this program."""
    r = central.repo
    erik, karin = r.account_by_username("adm-erik"), r.account_by_username("adm-karin")
    a, code = r.start_attach(erik, SITE, "south-1")
    site = sisal_site.Site(folder, {"central": "http://admin.localhost:8000", "node": "south-1", "db": f"dbname={DB}"})
    site.attach(code, r.packages.root_hash)
    r.confirm_attach(erik, a["id"], sisal_site.number(site.public))
    r.approve_attach(karin, a["id"])
    with site.connect() as con:
        site.sync(con)
    return site


def hold(con, central: Central, card: str, door: str) -> str:
    """Hold a card to a door at the site."""
    r = central.repo
    ref = next((k["ref"] for k in r.visitor_cards if k["card_no"] == card), None) or next(
        (c.credential_ref for c in r.cards if c.kind == "id" and c.status == "active" and card in (c.card_no, r.name(c.person_id).split()[0])), None)
    d = next(d for d in r.doors if d["name"] == door)
    return con.execute("SELECT check_card(%s, %s)", (r._ref("door", d["id"]), ref)).fetchone()[0]


def main() -> None:
    """Start everything, and take commands until the input ends."""
    empty_database()
    central = Central()
    with tempfile.TemporaryDirectory() as folder:
        site = attach(central, folder)
        con = site.connect()
        con.execute(f"GRANT site_web TO {LOGIN}")
        for name in ("adm-maja", "adm-karin", "adm-erik"):
            code = new_code()
            con.execute("SELECT add_server_code(%s, %s)", (name, code_hash(code)))
            print(f"CODE {name} {code}", flush=True)
        Server(local_app(LocalSettings(scheme="http", port=8100, database=f"dbname={DB} user={LOGIN}", require_client_cert=False)), 8100)
        threading.Thread(target=site.run, daemon=True).start()
        print("READY http://admin.localhost:8000 and http://site.localhost:8100", flush=True)
        for line in sys.stdin:
            what, *more = line.strip().split(maxsplit=2) or [""]
            if what == "quit":
                break
            if what == "offline":
                central.down()
                time.sleep(0.5)
                con.execute("UPDATE site_contact SET last_ok = now() - interval '40 minutes'")
            elif what == "online":
                central.up()
                con.execute("UPDATE site_link SET sync_wanted = now()")
            elif what == "door" and len(more) == 2:
                print(hold(con, central, *more), flush=True)
                continue
            print("OK" if what in ("offline", "online") else "Commands: offline, online, door <card> <door>, quit", flush=True)


if __name__ == "__main__":
    main()
