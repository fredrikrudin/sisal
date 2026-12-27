"""The set-up script for a site server, filled in for one site: site_setup.sh with the site's values and the program inside it.

The script is a file that people download, mail and leave in folders, so **nothing in it is secret**. The one-time code is asked for
when it runs, and the private key is made on the server. The program and its SQL are inside the script, so that nothing but Python
packages has to be fetched, and those are pinned by checksum.

The same input always gives the same file, byte for byte. The guide shows its SHA-256, so that the person at the server can see that
the file was not changed on the way."""
from __future__ import annotations

import hashlib
import shlex
from functools import lru_cache
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
# What goes into the script, and where each file is in the repository. In an image they lie in sisal_web/site_files/ (Dockerfile),
# where the check against the signed release covers them too
FILES = {"sisal_site.py": "tools", "sisal_keys.py": "tools", "site_requirements.txt": "tools", "site_database.sql": "db", "site_offline_local.sql": "db",
         "site_admin.sql": "db", "site_visitors.sql": "db"}
UNIT = {"sisal-site.service": "web/deploy/systemd"}
END = "SISAL_END_OF_FILE"                # ends each file inside the script


def content(name: str) -> str:
    """One of the files above."""
    packed = HERE / "site_files" / name
    return (packed if packed.is_file() else REPO / {**FILES, **UNIT}[name] / name).read_text(encoding="utf-8")


@lru_cache(maxsize=50)
def build(site: str, node: str, central: str, root_hash: str) -> str:
    """The finished script. Every value is quoted for the shell, whatever is in the name of the site."""
    files = []
    for name in FILES:
        text = content(name)
        if END in text or not text.endswith("\n"):
            raise ValueError(f"{name} cannot be put in the script")
        files.append(f"put {name} <<'{END}'\n{text}{END}")
    values = {"@FILES@": "\n".join(files), "@UNIT@": content("sisal-site.service").rstrip("\n"), "@NODE@": node, "@SITE_TEXT@": " ".join(site.split()),
              "@NODE_Q@": shlex.quote(node), "@SITE_Q@": shlex.quote(site), "@CENTRAL_Q@": shlex.quote(central), "@ROOT_Q@": shlex.quote(root_hash)}
    script = (HERE / "site_setup.sh").read_text(encoding="utf-8")
    head, tail = script.split("@FILES@")            # so that nothing inside the files is taken for a value
    for k, v in values.items():
        head, tail = head.replace(k, v), tail.replace(k, v)
    return head + values["@FILES@"] + tail


def checksum(script: str) -> str:
    """SHA-256 of the file, as sha256sum prints it."""
    return hashlib.sha256(script.encode()).hexdigest()
