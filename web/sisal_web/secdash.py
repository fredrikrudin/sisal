"""Security dashboard: panels, who may see each, and each admin's own choice of panels.

Roles: 'issuer' (guard/helpdesk, own site), 'admin' (full admin), 'setup' (full admin with the setup right).
A panel is computed only for a role it allows, so data never leaves the server for someone without the right.
Every panel counts only what belongs to the admin's sites. Panels marked "org" are about the whole installation, so only an
admin of every site has them. Issuers see their own reports only; they still cannot read the log.
"""
from __future__ import annotations

from collections import Counter
from datetime import timedelta

from .repo import now

ROLES = ("issuer", "admin", "setup")


def role_of(repo, acc) -> str:
    """The admin's dashboard role: 'issuer', 'admin' or 'setup'."""
    if repo.is_issuer(acc):
        return "issuer"
    return "setup" if acc.may_setup else "admin"


def _iso(d):
    """A date for JSON, or None."""
    return d.isoformat() if d else None


# ---------------------------------------------------------------- panels
def p_reports(r, acc):
    """Open security reports, newest first."""
    open_ = [x for x in r.security_reports if x["status"] == "open" and r.in_scope(acc, x["person_id"])]
    return {"count": len(open_), "items": [{"id": x["id"], "at": _iso(x["at"]), "person": r.name(x["person_id"]), "card_no": x["card_no"],
                                            "by": x["by"], "note": x["note"][:140], "held": x["held"]} for x in sorted(open_, key=lambda x: x["at"], reverse=True)[:5]]}


def p_my_reports(r, acc):
    """The issuer's own reports, with the outcome when closed."""
    mine = [x for x in r.security_reports if x["by"] == acc.username]
    return {"count": sum(x["status"] == "open" for x in mine),
            "items": [{"id": x["id"], "at": _iso(x["at"]), "person": r.name(x["person_id"]), "card_no": x["card_no"],
                       "status": x["status"], "outcome": x["outcome"]} for x in sorted(mine, key=lambda x: x["at"], reverse=True)[:5]]}


def p_held(r, acc):
    """Cards on hold."""
    held = [c for c in r.cards if c.held and c.status != "ended" and r.in_scope(acc, c.person_id)]
    return {"count": len(held), "items": [{"id": c.id, "card_no": c.card_no, "person": r.name(c.person_id)} for c in held[:5]]}


def p_lost(r, acc):
    """Cards ended as lost or stolen. Counts all of them; `since` is 30 days back, for the page."""
    since = now() - timedelta(days=30)
    ended = [c for c in r.cards if c.status == "ended" and c.end_reason in ("lost", "stolen") and r.in_scope(acc, c.person_id)]
    return {"count": len(ended), "since": _iso(since),
            "items": [{"card_no": c.card_no, "person": r.name(c.person_id), "reason": c.end_reason} for c in ended[-5:][::-1]]}


def p_consent(r, acc):
    """Cards in use whose holder has withdrawn the consent, or said no to a part of it. Someone must decide what to do.
    An optional part that was only left without a tick is not a no, so those cards are not here."""
    c = [c for c in r.cards if c.status == "active" and r.consent_state(c)["status"] in ("withdrawn", "partly", "declined")
         and r.in_scope(acc, c.person_id)]
    return {"count": len(c), "items": [{"card_no": x.card_no, "person": r.name(x.person_id), **{k: r.consent_state(x)[k] for k in ("status", "at")}}
                                       for x in sorted(c, key=lambda x: x.consents[-1]["at"], reverse=True)[:5]]}


def p_denied(r, acc):
    """Denied at doors in the last 24 hours, by door and by reason."""
    since = now() - timedelta(hours=24)
    d = [e for e in r.events if e.result == "deny" and e.at >= since and r.event_in_scope(acc, e)]
    return {"count": len(d), "unknown_cards": sum(e.person_id is None for e in d),
            "doors": [{"door": k, "count": v} for k, v in Counter(e.door for e in d).most_common(5)],
            "reasons": [{"reason": k or "no reason", "count": v} for k, v in Counter(e.reason for e in d).most_common(4)]}


def p_blocked(r, acc):
    """People who are blocked now, everywhere or at one of the admin's sites."""
    sites = r.site_names(acc)
    b = [p for p in r.people.values() if (p.blocked and r.in_scope(acc, p.id)) or any(s in sites for s in p.blocked_sites)]
    return {"count": len(b), "items": [{"id": p.id, "name": r.name(p.id)} for p in b[:5]]}


def p_locked(r, acc):
    """Accounts that are locked, and accounts with failed sign-ins."""
    t = now()
    locked = [a for a in r.accounts.values() if a.locked_until and a.locked_until > t and r.account_in_scope(acc, a)]
    failing = [a for a in r.accounts.values() if a.failed and a not in locked and r.account_in_scope(acc, a)]
    return {"locked": [{"username": a.username, "until": _iso(a.locked_until)} for a in locked],
            "failing": [{"username": a.username, "failed": a.failed} for a in sorted(failing, key=lambda a: -a.failed)[:5]]}


def p_factors(r, acc):
    """Sign-in methods added, removed or replaced in the last 7 days."""
    since = now() - timedelta(days=7)
    names = {a.id: a.username for a in r.accounts.values() if r.account_in_scope(acc, a)}
    ev = [e for e in r.factor_events if e["at"] >= since and (e["account_id"] in names or (r.everywhere(acc) and e["account_id"] not in r.accounts))]
    return {"count": len(ev), "recoveries": sum("replac" in e["what"] or "recover" in e["what"] for e in ev),
            "items": [{"at": _iso(e["at"]), "account": names.get(e["account_id"], "?"), "what": e["what"], "by": e["by"]} for e in ev[-6:][::-1]]}


def p_emergency(r, acc):
    """Emergency sign-ins that nobody has reviewed."""
    o = [x for x in r.emergency_sessions if not x["reviewed_by"]]
    return {"count": len(o), "items": [{"id": x["id"], "account": x["account"], "at": _iso(x["at"]), "reason": x["reason"]} for x in o]}


def p_pnr(r, acc):
    """Personnummer readings in the last 7 days: who and why, not whose."""
    since = now() - timedelta(days=7)
    reads = [x for x in r.sensitive_reads if x["at"] >= since and (r.everywhere(acc) or (x["person"] in r.people and r.in_scope(acc, x["person"])))]
    return {"count": len(reads), "by": [{"who": k, "count": v} for k, v in Counter(x["by"] for x in reads).most_common(5)],
            "items": [{"at": _iso(x["at"]), "by": x["by"], "reason": x["reason"]} for x in reads[-5:][::-1]]}


def p_keys(r, acc):
    """API keys in use, those not used for 30 days, those that end within 30 days, invitations nobody has answered, and people who ask
    for access."""
    act = [v for v in r.keys_for(acc) if v.in_use]
    stale = [v for v in act if (v.last_used or v.created_at) < now() - timedelta(days=30)]
    return {"active": len(act), "unused_30d": [v.name for v in stale], "ends_30d": [v.name for v in act if v.valid_to and v.valid_to <= (now() + timedelta(days=30)).date()],
            "invited": sum(r.invite_status(i) == "waiting" for i in r.invites_for(acc)),
            "asked": sum(bool(h.wanted) for h in r.holders_for(acc))}


def p_install(r, acc, settings=None, log_copy=None, guard=None):
    """Warnings and failures from the installation check, without live connections."""
    from .install import run_checks
    checks = run_checks(settings, r, log_copy=log_copy, guard=guard) if settings else []
    return {"summary": {k: sum(x["status"] == k for x in checks) for k in ("pass", "warn", "fail")},
            "items": [{"title": x["title"], "status": x["status"], "detail": x["detail"]} for x in checks if x["status"] in ("fail", "warn")][:6]}


def p_log(r, acc):
    """Failed sign-ins and refused requests in the last 24 hours, the addresses with the most, and whether the log is whole."""
    since = (now() - timedelta(hours=24)).strftime("%Y-%m-%dT%H:%M:%S")
    bad = [e for e in r.log_for(acc) if e["at"] >= since and e["category"] in ("signin", "refused") and e["result"] != "ok"]
    return {"count": len(bad), "failed": sum(e["category"] == "signin" for e in bad), "refused": sum(e["category"] == "refused" for e in bad),
            "addresses": [{"ip": k or "?", "count": v} for k, v in Counter(e["ip"] for e in bad).most_common(5)], "whole": r.seclog.verify()["ok"]}


def p_release(r, acc, guard=None):
    """Are the pages and the code those of the signed release? Checked now. Also the latest time that they were not."""
    now_ = guard.check() if guard else {"status": "not_set_up"}
    bad = next((x["at"] for x in reversed(r.release_checks) if x["status"] != "ok"), None)
    return {**now_, "last_bad": bad, "saved": len(r.release_checks)}


PANELS = {
    "reports":   {"title": "Open security reports", "roles": {"admin", "setup"}, "fn": p_reports,
                  "description": "Raised by issuers at the desk, newest first"},
    "my_reports": {"title": "My security reports", "roles": {"issuer"}, "fn": p_my_reports,
                  "description": "Reports you raised, and what admins did"},
    "held":      {"title": "Held cards", "roles": {"issuer", "admin", "setup"}, "fn": p_held,
                  "description": "Waiting for an admin to approve"},
    "lost":      {"title": "Lost and stolen cards", "roles": {"issuer", "admin", "setup"}, "fn": p_lost,
                  "description": "Cards ended as lost or stolen"},
    "consent":   {"title": "Consent withdrawn or refused", "roles": {"issuer", "admin", "setup"}, "fn": p_consent,
                  "description": "Cards in use without full consent"},
    "denied":    {"title": "Denied at doors, 24 h", "roles": {"admin", "setup"}, "fn": p_denied,
                  "description": "Which doors and why, including unknown cards"},
    "blocked":   {"title": "Blocked people", "roles": {"admin", "setup"}, "fn": p_blocked, "description": "Every card stopped"},
    "locked":    {"title": "Locked and failing sign-ins", "roles": {"admin", "setup"}, "fn": p_locked,
                  "description": "Accounts locked after failed attempts"},
    "log":       {"title": "Failed and refused, 24 h", "roles": {"admin", "setup"}, "fn": p_log,
                  "description": "From the security log: failed sign-ins, refused requests, and from which addresses"},
    "release":   {"title": "Pages and code", "roles": {"admin", "setup"}, "org": True, "fn": p_release,
                  "description": "Compared with the signed release, every hour and now"},
    "factors":   {"title": "Sign-in method changes, 7 days", "roles": {"admin", "setup"}, "fn": p_factors,
                  "description": "Passkeys and apps added, removed or replaced"},
    "emergency": {"title": "Emergency sign-ins to review", "roles": {"setup"}, "org": True, "fn": p_emergency,
                  "description": "Break-glass admin sessions nobody has reviewed"},
    "pnr":       {"title": "Personnummer reads, 7 days", "roles": {"setup"}, "fn": p_pnr,
                  "description": "Who read full personnummer, and why"},
    "keys":      {"title": "API keys", "roles": {"setup"}, "fn": p_keys,
                  "description": "In use, not used for 30 days, and soon ending"},
    "install":   {"title": "Installation check", "roles": {"setup"}, "org": True, "fn": p_install,
                  "description": "Warnings and failures (no live connections)"},
}

DEFAULTS = {
    "issuer": ["my_reports", "held", "consent", "lost"],
    "admin": ["release", "reports", "held", "consent", "denied", "locked", "log", "factors", "lost", "blocked"],
    "setup": ["release", "reports", "held", "consent", "install", "emergency", "denied", "locked", "log", "factors", "pnr", "keys", "lost", "blocked"],
}


def allowed(role: str, every_site: bool = True) -> list[str]:
    """The panels a role may see, in the order of PANELS."""
    return [k for k, v in PANELS.items() if role in v["roles"] and (every_site or not v.get("org"))]


def shown(repo, acc) -> list[str]:
    """The panels to show: the admin's own choice, else the default for the role, else DEFAULTS. Limited to what is
    allowed now."""
    role = role_of(repo, acc)
    ok = set(allowed(role, repo.everywhere(acc)))
    pick = repo.dashboard_prefs.get(acc.id) or repo.dashboard_defaults.get(role) or DEFAULTS[role]
    return [p for p in pick if p in ok]        # a role change takes panels away at once


def build(repo, acc, settings, log_copy=None, whole=None, guard=None) -> dict:
    """Everything the dashboard page needs. Only the panels that are shown are computed. acc may be limited to the site that
    is chosen on the page; whole is the account as it is, which decides the panels."""
    whole = whole or acc
    role, every = role_of(repo, whole), repo.everywhere(whole)
    ids = shown(repo, whole)
    data = {}
    for i in ids:
        fn = PANELS[i]["fn"]
        data[i] = fn(repo, acc, settings, log_copy, guard) if i == "install" else fn(repo, acc, guard) if i == "release" else fn(repo, acc)
    return {"role": role, "shown": ids, "own_choice": acc.id in repo.dashboard_prefs,
            "available": [{"id": k, "title": PANELS[k]["title"], "description": PANELS[k]["description"]} for k in allowed(role, every)],
            "role_defaults": {r: repo.dashboard_defaults.get(r) or DEFAULTS[r] for r in ROLES} if role == "setup" and every else None,
            "role_panels": {r: [{"id": k, "title": PANELS[k]["title"], "description": PANELS[k]["description"]} for k in allowed(r)]
                            for r in ROLES} if role == "setup" and every else None,
            "panels": data}


def set_prefs(repo, acc, panels: list[str] | None) -> None:
    """Save the admin's own choice and order. None goes back to the role's default."""
    if panels is None:
        repo.dashboard_prefs.pop(acc.id, None)
        return
    ok = set(allowed(role_of(repo, acc), repo.everywhere(acc)))
    bad = [p for p in panels if p not in ok]
    if bad:
        raise PermissionError("Your role cannot show: " + ", ".join(bad))
    repo.dashboard_prefs[acc.id] = list(dict.fromkeys(panels))


def set_role_default(repo, acc, role: str, panels: list[str]) -> None:
    """Set what a role sees by default. Needs the setup right, and cannot add panels the role may not see."""
    if role_of(repo, acc) != "setup" or not repo.everywhere(acc):
        raise PermissionError("Only an admin of every site with the setup right can change what a role sees by default")
    if role not in ROLES:
        raise ValueError("Unknown role")
    ok = set(allowed(role))
    bad = [p for p in panels if p not in ok]
    if bad:
        raise PermissionError(f"The {role} role cannot see: " + ", ".join(bad))
    repo.dashboard_defaults[role] = list(dict.fromkeys(panels))
    repo.log(acc.username, "security dashboard default changed", f"{role}: {', '.join(panels)}")
