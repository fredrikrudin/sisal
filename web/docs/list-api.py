#!/usr/bin/env python3
"""Writes API_INTERNAL.md: every address in SISAL, read from the code. Run it from web/ after adding or changing an endpoint:

    python docs/list-api.py            # needs requirements.txt
    python docs/list-api.py --check    # only says whether the file is up to date

What each address does comes from its docstring, so correct a wrong line there and not in the list."""
import importlib
import os
import pkgutil
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
os.environ["SISAL_NO_AUTOAPP"] = "1"

from fastapi import APIRouter  # noqa: E402
from fastapi.routing import APIRoute  # noqa: E402

import sisal_siteadmin.auth  # noqa: E402
import sisal_siteadmin.views  # noqa: E402
import sisal_web.auth  # noqa: E402
import sisal_web.views  # noqa: E402

# The dependency that decides, strictest first: a caller can depend on another one
WHO = {
    "fresh_caller": "Setup admin of every site, fresh passkey", "org_settings_caller": "Setup admin of every site", "settings_caller": "Setup admin",
    "full_admin_caller": "Admin, not issuer", "admin_caller": "Admin or issuer", "user_caller": "Card holder", "customer_caller": "Partner company",
    "fresh_or_enroll": "Enrolment session, or signed in with a fresh proof", "enroll_or_full_caller": "Enrolment session, or signed in", "any_full_caller": "Anyone signed in",
    "fresh_holder": "Holder of API keys, fresh passkey", "holder_caller": "Holder of API keys",
    "guest_client": "Key with `guests`", "vehicle_client": "Key with `vehicles` or `guests`", "card_client": "Key with `verify`", "active_client": "Any key", "verify_client": "Any key",
}
WHO_SITE = {"admin_caller": "Site admin", "staff_caller": "Site staff"}
SIGNED = "/api/site/v1"
CHECKED_INSIDE = {"/api/verify/v1/permit-clearance": "Key with `permit_clearance`"}      # the endpoint itself asks for the scope
SECTIONS = (
    ("Sign-in and session", "/api/auth/", "Both hosts. Without a role in the table, the address checks the stage of the session itself."),
    ("Card holders", "/api/user/", "Public host. Own data only."),
    ("Partner companies", "/api/customer/", "Public host. Own company only."),
    ("Holders of API keys", "/api/keys/", "Public host, with a cookie of its own. Own keys only. `/open/` is without sign-in."),
    ("Without sign-in", ("/api/scan/", "/api/consent/", "/api/branding", "/api/health"), "Public host. `/api/branding` and `/api/health` are on both."),
    ("Administration", "/api/admin/", "Admin host. Everyone is limited to their own sites."),
    ("Setup and settings", "/api/settings", "Admin host. A setup admin of some sites sees and changes only those."),
    ("Other systems", "/api/verify/v1/", "Described in [API.md](API.md)."),
    ("Site servers", SIGNED + "/", "Admin host. Described in [API.md](API.md#site-servers)."),
)
INTRO = """# Every address in SISAL

> **Made by `list-api.py`. Do not edit by hand.** Run `python docs/list-api.py` from `web/` after adding or changing an endpoint.

SISAL's own pages use most of these. They take a session cookie and a CSRF token, and **can change without notice**, so do not build another system on them. Other systems use the [API for systems](API.md), and [INTEGRATIONS.md](INTEGRATIONS.md) says how to connect them.

- **Send** lists the fields of the JSON body. `?` means optional, and *query* means that it goes in the address. Types and limits are in the file named above each table.
- **Who** is what the address asks for before it runs. The rules in `repo.py` can refuse more, see [the code guide](CODE_GUIDE.md#who-may-call-what).
- *Fresh* means that a second factor was proven in the last five minutes.
- **What** is the docstring in the code.
"""


def routes(modules) -> list[APIRoute]:
    """Every endpoint in the routers of these modules, once each."""
    found = {}
    for m in modules:
        for router in vars(m).values():
            if isinstance(router, APIRouter):
                found |= {id(r): (m.__name__, r) for r in router.routes if isinstance(r, APIRoute)}
    return list(found.values())


def names(dependant) -> set[str]:
    """The names of all dependencies of an endpoint, also those of dependencies."""
    return {n for d in dependant.dependencies for n in {d.call.__name__} | names(d)}


def fields(r: APIRoute) -> str:
    """What the caller sends."""
    out = []
    for p in r.dependant.body_params:
        model = p.field_info.annotation
        out += [f"`{n}`" + ("" if f.is_required() else "?") for n, f in model.model_fields.items()] if hasattr(model, "model_fields") else [f"`{p.name}`"]
    return ", ".join(out + [f"`{p.name}`" + ("" if p.field_info.is_required() else "?") + " (query)" for p in r.dependant.query_params])


def what(r: APIRoute) -> str:
    """The docstring on one line. A path in front, as in verify.py, is left out."""
    text = " ".join((r.endpoint.__doc__ or "").split())
    text = re.sub(r"^(GET|POST|DELETE) /api\S*, (?:optionally \S+ ?[^:]*: ?|)", "", text)
    text = "`".join(t if i % 2 else t.replace("<", "&lt;") for i, t in enumerate(text.split("`")))      # code is shown as it is
    return (text[:1].upper() + text[1:]).replace("|", "\\|")


def table(rows, who: dict) -> list[str]:
    """One table."""
    out = ["| Address | Send | Who | What |", "|---|---|---|---|"]
    for r in rows:
        has = names(r.dependant)
        role = CHECKED_INSIDE.get(r.path) or next((w for n, w in who.items() if n in has), "The signature" if r.path.startswith(SIGNED) else "")
        out.append(f"| `{' '.join(sorted(r.methods))} {r.path}` | {fields(r)} | {role} | {what(r)} |")
    return out


def page() -> str:
    """The whole file."""
    from sisal_web.config import Settings
    from sisal_web.main import create_app
    views = [importlib.import_module(f"sisal_web.views.{m.name}") for m in pkgutil.iter_modules(sisal_web.views.__path__)]
    central = routes([sisal_web.auth, *views])
    central += [("sisal_web.main", r) for r in create_app(Settings()).routes if isinstance(r, APIRoute)]
    out, left = [INTRO], list(central)
    for title, prefix, text in SECTIONS:
        mine = [(m, r) for m, r in left if r.path.startswith(prefix)]
        left = [x for x in left if x not in mine]
        files = ", ".join(f"[`{f}`](../{f})" for f in dict.fromkeys(m.replace(".", "/") + ".py" for m, _ in mine))
        out += [f"## {title}", "", f"{text} Code: {files}.", "", *table([r for _, r in mine], WHO), ""]
    if left:
        sys.exit("No section for: " + ", ".join(r.path for _, r in left))
    site = routes([sisal_siteadmin.auth, sisal_siteadmin.views])
    out += ["## The site's own admin pages", "", "Another program, on the server at each site ([SITE_ADMIN.md](SITE_ADMIN.md)). Code: [`sisal_siteadmin/`](../sisal_siteadmin/).", "",
            *table([r for _, r in site], WHO_SITE), ""]
    return "\n".join(out)


if __name__ == "__main__":
    file, text = HERE / "API_INTERNAL.md", page()
    if "--check" in sys.argv:
        ok = file.exists() and file.read_text(encoding="utf-8") == text
        sys.exit(0 if ok else "API_INTERNAL.md is out of date. Run python docs/list-api.py")
    file.write_text(text, encoding="utf-8")
    print(f"{file.name}: {sum(line.startswith('| `') for line in text.splitlines())} addresses")
