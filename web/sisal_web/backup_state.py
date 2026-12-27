"""What is in a backup, and how it is put back.

Two kinds, which are made, kept and restored separately:

    full       everything: people, cards, pictures, access, guests, settings, accounts and logs
    settings   the settings, and the accounts that sign in with SISAL itself, with the people who have them. No cards, pictures,
               access, guests or logs. An account that signs in through an identity provider (Account.provider) is left out

Every attribute of the repo is in exactly one of the groups below. A test fails for one that is not, so a new kind of data
cannot be forgotten.

**What has been stopped stays stopped.** Old data is dangerous in an access system: a stolen card would open doors again, and an
admin who has left could sign in. A restore in the running system therefore compares with what is there now. See plan().

The content is JSON with a tag for each type that JSON does not have. Never pickle: reading that can run code.
"""
from __future__ import annotations

import base64
import dataclasses
import itertools
import json
from datetime import date, datetime, time, timedelta

from .backup_file import BackupError
from .api_keys import KeyHolder, KeyInvite
from .branding import Logo
from .crypto import DataKey
from .quick import QuickScreen
from .repo import (Account, Card, DemoRepo, Enrolment, Event, Org, Passkey, Person, Photo, Request, Right, VerifyClient, Visit, now)
from .schedule import Booking, Schedule
from .sites import SECOND

SCHEMA = 1                                # raise it when an older SISAL could not read the content correctly
SCOPES = ("full", "settings")

# ------------------------------------------------------------------ what belongs where
SETTINGS = {"locations", "zone_list", "doors", "groups", "designs", "card_zones", "card_text", "branding", "logo", "providers", "sites",
            "site_policy", "site_policy_org", "own_directory", "smtp", "site_smtp", "site_alarm", "reply_mail", "dashboard_prefs", "dashboard_defaults",
            "permit_schemes", "issuer_zones", "policy", "verify_clients", "quick_screens"}
ACCOUNTS = {"accounts", "admin_rights"}
DATA = {"people", "cards", "photos", "rights", "requests", "visits", "orgs", "schedules", "permit_clearances", "directory_links", "security_reports"}
# What has happened. In every full backup, but a restore in the running system never turns it back
HISTORY = {"events", "scans", "sensitive_reads", "mail_log", "factor_events", "enrolments", "emergency_sessions", "org_agreements", "off_requests", "visitor_cards", "site_visits",
           "key_holders", "key_invites"}      # or a removed holder, or a passkey that was replaced after a theft, would come back
OWN = {"backup", "emergency"}             # the settings for backups, and the key pairs of the emergency account. A restore in the running system
                                          # leaves them
# Not in a backup: they belong to this run of the server. The security log and the ids are saved in their own way
NOT_SAVED = {"keys", "seclog", "scan_base", "staff_base", "reply_skip", "reply_status", "backup_dir", "backup_key_waiting", "backup_request",
             "backup_errors",
             "packages", "site_attach", "site_term", "site_alarm_mail", "site_alarm_told",
             "releases", "release_checks"}     # a restore must never replace the signed releases; alarms are in the security log
# Lists that other data points into, and what tells their rows apart. What was added after the backup stays
STRUCTURE = {"locations": "id", "doors": "id", "groups": "id", "designs": "id", "providers": "id", "sites": "id", "zone_list": "name", "card_zones": "letter"}

TYPES = {c.__name__: c for c in (Account, Passkey, Person, Photo, Enrolment, VerifyClient, Card, Right, Request, Visit, Event, Org, Booking, Schedule, Logo, QuickScreen, KeyHolder, KeyInvite)}


# ------------------------------------------------------------------ to and from JSON
def encode(x):
    """A value as plain JSON. Raises TypeError for a type that is not known, rather than losing something."""
    if x is None or type(x) in (bool, int, float, str):
        return x
    if type(x) is list:
        return [encode(v) for v in x]
    if type(x) is dict:
        if all(type(k) is str for k in x) and "$" not in x:
            return {k: encode(v) for k, v in x.items()}
        return {"$": "dict", "v": [[encode(k), encode(v)] for k, v in x.items()]}
    if type(x) in (tuple, set):
        return {"$": type(x).__name__, "v": [encode(v) for v in x]}
    if type(x) is bytes:
        return {"$": "bytes", "v": base64.b64encode(x).decode()}
    if type(x) in (datetime, date, time):
        return {"$": type(x).__name__, "v": x.isoformat()}
    if type(x) is timedelta:
        return {"$": "timedelta", "v": x.total_seconds()}
    if TYPES.get(type(x).__name__) is type(x):
        return {"$": type(x).__name__, "v": {f.name: encode(getattr(x, f.name)) for f in dataclasses.fields(x)}}
    raise TypeError(f"{type(x).__name__} cannot be saved in a backup; see backup_state.py")


_READ = {"dict": lambda v: {decode(k): decode(x) for k, x in v}, "tuple": lambda v: tuple(decode(x) for x in v), "set": lambda v: {decode(x) for x in v},
         "bytes": lambda v: base64.b64decode(v), "datetime": datetime.fromisoformat, "date": date.fromisoformat, "time": time.fromisoformat,
         "timedelta": lambda v: timedelta(seconds=v)}


def decode(x):
    """The value that encode() was given. A field that is missing, because the backup is older, gets its default."""
    if isinstance(x, list):
        return [decode(v) for v in x]
    if not isinstance(x, dict):
        return x
    if "$" not in x:
        return {k: decode(v) for k, v in x.items()}
    if x["$"] in _READ:
        return _READ[x["$"]](x["v"])
    return TYPES[x["$"]](**{k: decode(v) for k, v in x["v"].items()})


# ------------------------------------------------------------------ taking a copy
def saved(repo, scope: str) -> dict:
    """The attributes that a backup of this kind has, by name."""
    every = {k: v for k, v in vars(repo).items() if k not in NOT_SAVED and not k.startswith("_")}
    # Which computer a quick login screen is connected to is left out, or a stolen one could show the names and make codes again
    every["quick_screens"] = [dataclasses.replace(q, token_hash=None, connected_at=None) for q in repo.quick_screens]
    if scope == "full":
        return every
    accounts = {i: a for i, a in repo.accounts.items() if a.provider is None}
    names, people = {a.username for a in accounts.values()}, {a.person_id for a in accounts.values()}
    return {**{k: every[k] for k in SETTINGS | OWN}, "accounts": accounts, "admin_rights": [g for g in repo.admin_rights if g["account"] in names],
            "people": {i: p for i, p in repo.people.items() if i in people}, "orgs": repo.orgs}      # a partner's account needs its company


def dump(repo, scope: str) -> bytes:
    """The content of a backup. It holds the data key, without which the encrypted fields could not be read on another server,
    so it must never be written anywhere without encryption."""
    if repo.keys.demo_secret is None:
        raise BackupError("In production the backup is made by the command sisal_web.backup_db")
    for attempt in range(5):                       # not every change takes the lock, so a list may grow while it is read
        try:
            with repo._lock:
                state = {"schema": SCHEMA, "scope": scope, "at": now().isoformat(), "next_id": repo.next_id(),
                         "data_key": base64.b64encode(repo.keys.demo_secret).decode(),
                         "data": {k: encode(v) for k, v in saved(repo, scope).items()}, "log": repo.seclog.export() if scope == "full" else None}
            return json.dumps(state, ensure_ascii=False, separators=(",", ":")).encode()
        except RuntimeError:
            if attempt == 4:
                raise
    raise AssertionError


def parse(content: bytes) -> dict:
    """The content of a backup with real objects in it. Raises BackupError."""
    try:
        state = json.loads(content)
        if state["schema"] > SCHEMA:
            raise BackupError("The backup was made by a newer version of SISAL")
        if state["scope"] not in SCOPES:
            raise ValueError
        state["data"] = {k: decode(v) for k, v in state["data"].items() if k in SETTINGS | ACCOUNTS | DATA | HISTORY | OWN}
        state["data_key"] = base64.b64decode(state["data_key"])
        return state
    except BackupError:
        raise
    except (ValueError, KeyError, TypeError, AttributeError):
        raise BackupError("The backup cannot be read by this version of SISAL") from None


def _policy(repo, values: dict) -> dict:
    """The saved security policy, with the default for a setting that is newer than the backup."""
    return {**DemoRepo(repo.keys).policy, **values}


# ------------------------------------------------------------------ on a new server
def load(repo, state: dict) -> None:
    """Fill an empty repo with a backup, exactly as it was. Only when the server starts: nothing is there to compare with."""
    secret = state["data_key"]
    repo.keys.replace({1: DataKey(secret)}, 1, secret)
    for k, v in state["data"].items():
        setattr(repo, k, v)
    repo.policy = _policy(repo, repo.policy)
    repo._ids = itertools.count(state["next_id"] + 1)
    if state["log"]:
        repo.seclog.load(state["log"])


# ------------------------------------------------------------------ in the running system
def plan(repo, state: dict, accounts_too: bool) -> tuple[dict, dict]:
    """Work out a restore without changing anything. Returns the new attributes, for commit(), and a summary for the admins.

    Stays as it is now: blocks, cards that have ended or are held, access that ended earlier, API keys, revoked clearances, answers
    about consent, visits, which computers are connected as quick login screens, guests whose details were deleted, a second approver that is on, and everything in HISTORY.

    Accounts keep the sign-in methods and admin rights they have now, or a passkey removed after a theft would work again.
    accounts_too puts those back as well. An account made after the backup always stays, so nobody is locked out."""
    if state["data_key"] != repo.keys.demo_secret:
        raise BackupError("The backup is from another installation. Restore it when the server starts, see the documentation")
    old, new = vars(repo), dict(state["data"])
    full = state["scope"] == "full"
    s = {"scope": state["scope"], "made_at": state["at"], "accounts_too": accounts_too, "kept_stopped": 0, "guests_left_out": 0, "people_gone": 0, "cards_gone": 0}
    for k in OWN:
        new.pop(k, None)
    new["policy"] = _policy(repo, new["policy"])
    for k in SECOND:                               # turning one off takes two admins of its own
        new["policy"][k] = new["policy"][k] or repo.policy[k]
    revoked = {v.id: v for v in repo.verify_clients if v.revoked_at}
    for v in new["verify_clients"]:
        if v.id in revoked and not v.revoked_at:
            v.revoked_at = revoked[v.id].revoked_at
            s["kept_stopped"] += 1
    # A key that is still here stays as it is now: one that was replaced after a leak, or lost a right, must not get it back
    there = {v.id: v for v in repo.verify_clients}
    new["verify_clients"] = [there.get(v.id, v) for v in new["verify_clients"]]
    screens = {q.id: q for q in repo.quick_screens}
    for q in new.setdefault("quick_screens", []):  # a backup from before the screens has none
        there = screens.get(q.id)
        q.token_hash, q.connected_at = (there.token_hash, there.connected_at) if there else (None, None)
    if full:
        for k in HISTORY:
            new[k] = old[k]
        _keep_stopped(repo, new, s)
    else:
        for k, key in STRUCTURE.items():
            there = {x[key] for x in new[k]}
            new[k] = new[k] + [x for x in old[k] if x[key] not in there]
        there = {v.id for v in new["verify_clients"]}
        new["verify_clients"] += [v for v in repo.verify_clients if v.id not in there]
        there = {q.id for q in new["quick_screens"]}
        new["quick_screens"] += [q for q in repo.quick_screens if q.id not in there]
        new["permit_schemes"] = {**repo.permit_schemes, **new["permit_schemes"]}
        # Only people and companies that are missing are added; the others are not settings
        new["people"], new["orgs"] = {**new["people"], **repo.people}, {**new["orgs"], **repo.orgs}
    # The key of a site server and how far it has come: a restore must neither cut off a server nor let an old one back in
    servers = {x["id"]: x for x in repo.sites}
    new["sites"] = [servers.get(x["id"], x) for x in new["sites"]]
    _accounts(repo, new, accounts_too, s)
    s.update(people=len(new["people"]) if full else None, cards=len(new["cards"]) if full else None,
             accounts=sum(a.provider is None for a in state["data"]["accounts"].values()))
    return new, s


def _keep_stopped(repo, new: dict, s: dict) -> None:
    """For a full restore: carry over what has been stopped since the backup, and count it in s."""
    now_people = {p.ref: p for p in repo.people.values()}
    for p in new["people"].values():
        q = now_people.get(p.ref)
        if not q:
            continue
        s["kept_stopped"] += (q.blocked and not p.blocked) + len(set(q.blocked_sites) - set(p.blocked_sites))
        p.blocked, p.blocked_by_org = p.blocked or q.blocked, p.blocked_by_org or q.blocked_by_org
        p.blocked_sites = sorted({*p.blocked_sites, *q.blocked_sites})
    # A visit that is gone was deleted because its time was up, and the guest's details must not come back
    visits = {v.ref: v for v in repo.visits}
    gone = {v.id for v in new["visits"] if v.ref not in visits}
    guests = {v.person_id for v in new["visits"] if v.id in gone} - {v.person_id for v in new["visits"] if v.id not in gone}
    guests = {i for i in guests if new["people"][i].kind == "guest"}
    s["guests_left_out"] = len(guests)
    new["visits"] = [visits[v.ref] for v in new["visits"] if v.id not in gone]
    new["cards"] = [c for c in new["cards"] if c.visit_id not in gone and c.person_id not in guests]
    new["people"] = {i: p for i, p in new["people"].items() if i not in guests}
    for k in ("rights", "requests"):
        new[k] = [x for x in new[k] if x.person_id not in guests]
    new["directory_links"] = [x for x in new["directory_links"] if x["person_id"] not in guests]
    cards = {c.qr_ref: c for c in repo.cards}
    for c in new["cards"]:
        q = cards.pop(c.qr_ref, None)
        if not q:
            continue
        if q.status == "ended" and c.status != "ended":
            c.status, c.end_reason = "ended", q.end_reason
            s["kept_stopped"] += 1
        c.held = c.held or q.held
        c.valid_to = min(c.valid_to, q.valid_to)
        if len(q.consents) > len(c.consents):
            c.consents = q.consents
    s["cards_gone"] = sum(c.status != "ended" for c in cards.values())       # issued since: they stop working
    s["people_gone"] = len({p.ref for p in repo.people.values()} - {p.ref for p in new["people"].values()})
    rights = {r.id: r for r in repo.rights}
    for r in new["rights"]:
        if r.id in rights and rights[r.id].valid_to < r.valid_to:
            r.valid_to = rights[r.id].valid_to
            s["kept_stopped"] += 1
    ended = {x["id"]: x for x in repo.permit_clearances if x["revoked_at"]}
    for x in new["permit_clearances"]:
        if x["id"] in ended and not x["revoked_at"]:
            x["revoked_at"], x["revoked_by"] = ended[x["id"]]["revoked_at"], ended[x["id"]]["revoked_by"]
            s["kept_stopped"] += 1
    ids = {c.id for c in new["cards"]}
    new["security_reports"] = [x for x in repo.security_reports if x["person_id"] in new["people"] and x["card_id"] in ids]


def _accounts(repo, new: dict, accounts_too: bool, s: dict) -> None:
    """Which accounts and admin rights there are after the restore."""
    # The emergency account always stays as it is now, or a key that was taken away after a theft would work again
    before, now_refs = {a.ref: a for a in new["accounts"].values() if a.admin_kind != "emergency"}, {a.ref for a in repo.accounts.values()}
    back = {a.ref for a in before.values() if a.ref in now_refs} if accounts_too else set()
    # Only an admin right that was taken back before anyone confirmed it deletes an account. It stays deleted
    missing = [a for a in before.values() if a.ref not in now_refs and a.status != "pending"]
    accounts = [before[a.ref] if a.ref in back else a for a in repo.accounts.values()] + missing
    names = {a.username for a in [*missing, *(before[r] for r in back)]}
    new["admin_rights"] = [g for g in new["admin_rights"] if g["account"] in names] + [g for g in repo.admin_rights if g["account"] not in names]
    new["accounts"] = {a.id: a for a in accounts}
    for a in accounts:                             # an account always has its person, and a partner its company
        if a.person_id not in new["people"]:
            new["people"][a.person_id] = repo.people[a.person_id]
        for i in (a.org_id, new["people"][a.person_id].org_id):
            if i is not None and i not in new["orgs"]:
                new["orgs"][i] = repo.orgs[i]
    s["accounts_back"] = len(names)
    s["accounts_since"] = sum(a.ref not in before for a in accounts)


def commit(repo, new: dict, state: dict) -> None:
    """Put the plan in place. The caller holds the lock, and signs everybody out afterwards."""
    old_months = repo.policy["log_retention_months"]
    for k, v in new.items():
        setattr(repo, k, v)
    repo._ids = itertools.count(max(repo.next_id(), state["next_id"]) + 1)      # never reuse a number that the log mentions
    repo.seclog.shorten(old_months, repo.policy["log_retention_months"])
