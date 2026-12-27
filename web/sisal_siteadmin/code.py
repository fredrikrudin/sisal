"""Makes a one-time code for somebody's first passkey at this site, or when no admin here can sign in:

    sudo -u postgres python -m sisal_siteadmin.code adm-maja "dbname=sisal_site"

Run it on the server as the owner of the site's database. The person must be in the list from central. Check their ID first.
The code is shown once, works once and for 30 minutes, and is written to the log as made on the server."""
from __future__ import annotations

import secrets
import sys

import psycopg

from .auth import code_hash

ALPHABET = "23456789ABCDEFGHJKMNPQRSTVWXYZ"          # no look-alikes


def new_code() -> str:
    """Twenty random characters in groups of five, about 98 bits."""
    return "-".join("".join(secrets.choice(ALPHABET) for _ in range(5)) for _ in range(4))


def main(args: list[str]) -> None:
    """Prints the code, or why there is none."""
    if len(args) not in (1, 2):
        sys.exit(__doc__)
    code = new_code()
    try:
        with psycopg.connect(args[1] if len(args) == 2 else "dbname=sisal_site") as c:
            c.execute("SELECT add_server_code(%s, %s)", (args[0], code_hash(code)))
    except psycopg.Error as e:
        sys.exit(f"STOPPED: {e.diag.message_primary or e}")
    print(f"Code for {args[0]}, for 30 minutes: {code}")


if __name__ == "__main__":
    main(sys.argv[1:])
