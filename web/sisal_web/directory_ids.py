"""Links from a person to their accounts in other directories: Active Directory, Entra ID, or any other system.

These are for matching and sync only. They never let anyone sign in; sign-in identities are person_identity
(db/holder_identities.sql). Values are checked and stored in one canonical form, so a lookup is exact.

  * AD: the account's objectSid (S-1-5-21-a-b-c-RID), and optionally its objectGUID. The SID is the key;
    the GUID survives a move to another domain, where the SID changes (the old one stays in sIDHistory).
  * Entra ID: the user's object ID and the tenant ID, both GUIDs. Object IDs are random GUIDs, so the object ID
    alone is the key.
  * The tenant ID and the AD domain are normally set on the organisation (own company or partner) and inherited;
    a person has their own value only where it differs.
  * Other: a system name and the ID that system uses.
"""
from __future__ import annotations

import re
import unicodedata

KINDS = ("ad", "entra", "other")
_GUID = re.compile(r"^\{?([0-9a-fA-F]{8})-?([0-9a-fA-F]{4})-?([0-9a-fA-F]{4})-?([0-9a-fA-F]{4})-?([0-9a-fA-F]{12})\}?$")
_SID = re.compile(r"^S-1-5-21-(\d{1,10})-(\d{1,10})-(\d{1,10})-(\d{1,10})$", re.IGNORECASE)
_SYSTEM = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 ._-]{1,49}$")


class DirectoryIdError(ValueError):
    """The value is not a valid directory ID. The message is written for the person who typed it."""
    pass


def guid(value: str, what: str = "GUID") -> str:
    """A GUID in lower case with dashes. Accepts braces and missing dashes; refuses the empty GUID."""
    m = _GUID.match((value or "").strip())
    if not m:
        raise DirectoryIdError(f"{what} must be a GUID, like 0f8fad5b-d9cb-469f-a165-70867728950e")
    g = "-".join(m.groups()).lower()
    if g == "00000000-0000-0000-0000-000000000000":
        raise DirectoryIdError(f"{what} cannot be the empty GUID")
    return g


def sid(value: str) -> str:
    """A domain account SID in its normal form. Refuses built-in accounts (RID under 1000)."""
    m = _SID.match((value or "").strip())
    if not m:
        raise DirectoryIdError("The SID must be a domain account SID, like S-1-5-21-1004336348-1177238915-682003330-1105")
    parts = [int(x) for x in m.groups()]
    if any(x > 0xFFFFFFFF for x in parts):
        raise DirectoryIdError("A part of the SID is too large")
    if parts[3] < 1000:
        raise DirectoryIdError("That SID is a built-in account (RID under 1000), not a person's account")
    return "S-1-5-21-" + "-".join(str(x) for x in parts)


_DOMAIN = re.compile(r"[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?(\.[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)*")


def domain(value: str) -> str:
    """A DNS domain name in lower case, without a trailing dot."""
    d = (value or "").strip().lower().rstrip(".")
    if len(d) > 253 or not _DOMAIN.fullmatch(d):
        raise DirectoryIdError("The domain must be a DNS name, like corp.example.se")
    return d


def other(system: str, external_id: str) -> tuple[str, str]:
    """The system name and ID for a directory SISAL has no special rules for, cleaned and checked."""
    s = unicodedata.normalize("NFKC", system or "").strip()
    v = unicodedata.normalize("NFKC", external_id or "").strip()
    if not _SYSTEM.match(s):
        raise DirectoryIdError("Name the system with 2 to 50 letters, digits, spaces, dots, dashes or underscores")
    if not 1 <= len(v) <= 200 or any(unicodedata.category(c)[0] == "C" for c in v):
        raise DirectoryIdError("The ID must be 1 to 200 printable characters")
    return s, v


def normalise(kind: str, f: dict) -> dict:
    """Returns the stored link: kind, key (unique per directory), and the display fields."""
    if kind == "ad":
        s = sid(f.get("sid", ""))
        g = guid(f["object_guid"], "objectGUID") if f.get("object_guid") else None
        d = domain(f["domain"]) if (f.get("domain") or "").strip() else None      # None = inherit from the organisation
        return {"kind": "ad", "key": s, "sid": s, "object_guid": g, "domain": d}
    if kind == "entra":
        t = guid(f["tenant_id"], "The tenant ID") if (f.get("tenant_id") or "").strip() else None   # None = inherit
        o = guid(f.get("object_id", ""), "The object ID")
        return {"kind": "entra", "key": o, "tenant_id": t, "object_id": o}
    if kind == "other":
        s, v = other(f.get("system", ""), f.get("external_id", ""))
        return {"kind": "other", "key": f"{s.lower()}/{v}", "system": s, "external_id": v}
    raise DirectoryIdError("Choose AD, Entra ID or other")
