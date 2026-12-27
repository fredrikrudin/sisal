"""Setup and settings > Backup. Only for admins of every site with the setup right (org_settings_caller).

The recovery key, asking for a restore and carrying one out need a passkey proven in the last five minutes: a session that
somebody left open is not enough. A recovery key that is sent here is used once and never saved or logged."""
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from .. import backups
from ..deps import Caller, org_settings_caller
from .settings import _run

router = APIRouter(prefix="/api/settings/backup")


def fresh_caller(c: Caller = Depends(org_settings_caller)) -> Caller:
    """As org_settings_caller, with a passkey proven in the last five minutes (step-up)."""
    if not c.session.fresh():
        raise HTTPException(403, "Confirm it's you again with your passkey")
    return c


def _iso(x: dict | None, *keys: str) -> dict | None:
    """Some values of a dict for JSON, with times as text."""
    return x and {k: x[k].isoformat() if hasattr(x[k], "isoformat") else x[k] for k in keys}


@router.get("")
def overview(request: Request, c: Caller = Depends(org_settings_caller)):
    """Everything the page shows. Never a key."""
    r = request.app.state.repo
    r._backup_admin(c.whole)
    try:
        waiting = r._waiting_key()
    except LookupError:
        waiting = None
    q, mine = r.waiting_restore(), lambda x: x["person_id"] == c.whole.person_id
    return {"folder": str(r.backup_dir) if r.backup_dir else None, "folder_problem": backups.folder_problem(r.backup_dir),
            "key": _iso(r.backup["key"], "key_id", "by", "at", "approved_by"),
            "waiting_key": waiting and {**_iso(waiting, "key_id", "by", "at", "until", "saved"), "mine": mine(waiting)},
            "plans": {s: {**{k: v for k, v in p.items() if k != "since"}, "title": backups.SCOPES[s], "late": r.backup_late(s),
                          "next": backups.next_slot(p, backups.now()).isoformat() if p["on"] else None,
                          "error": _iso(r.backup_errors.get(s), "at", "error")} for s, p in r.backup["plans"].items()},
            "files": r.backup_files(),
            "restore": q and {**_iso(q, "id", "file", "scope", "made_at", "key_id", "accounts_too", "reason", "by", "at", "until"), "mine": mine(q)}}


# ---- the recovery key
class KeyIn(BaseModel):
    """A recovery key as it was typed."""
    recovery_key: str = Field(min_length=56, max_length=100)


class KeyIdIn(BaseModel):
    """The name of the key that the approver saw."""
    key_id: str = Field(pattern=r"^[0-9A-F]{16}$")


@router.post("/key")
def new_key(request: Request, c: Caller = Depends(fresh_caller)):
    """Make a recovery key. This answer is the only time it is shown."""
    return _run(lambda: request.app.state.repo.new_backup_key(c.whole))


@router.post("/key/confirm")
def confirm_key(body: KeyIn, request: Request, c: Caller = Depends(org_settings_caller)):
    """The maker shows that the key is saved."""
    _run(lambda: request.app.state.repo.confirm_backup_key(c.whole, body.recovery_key))
    return {"ok": True}


@router.post("/key/approve")
def approve_key(body: KeyIdIn, request: Request, c: Caller = Depends(fresh_caller)):
    """A second admin approves the key."""
    _run(lambda: request.app.state.repo.approve_backup_key(c.whole, body.key_id))
    return {"ok": True}


@router.post("/key/drop")
def drop_key(request: Request, c: Caller = Depends(org_settings_caller)):
    """Say no to a key that waits."""
    _run(lambda: request.app.state.repo.drop_backup_key(c.whole))
    return {"ok": True}


# ---- schedules and files
class PlanIn(BaseModel):
    """One schedule. at is local time. weekday counts only when every is 'week', 0 = Monday."""
    scope: str = Field(pattern=r"^(full|settings)$")
    on: bool
    every: str = Field(pattern=r"^(6h|12h|day|week)$")
    at: str = Field(pattern=r"^\d\d:\d\d$")
    weekday: int = Field(ge=0, le=6)
    keep_days: int = Field(ge=backups.KEEP_DAYS[0], le=backups.KEEP_DAYS[1])


@router.post("/plan")
def plan(body: PlanIn, request: Request, c: Caller = Depends(org_settings_caller)):
    """Save a schedule."""
    _run(lambda: request.app.state.repo.set_backup_plan(c.whole, body.scope, body.model_dump(exclude={"scope"})))
    return {"ok": True}


class ScopeIn(BaseModel):
    """Which kind of backup."""
    scope: str = Field(pattern=r"^(full|settings)$")


@router.post("/run")
def run(body: ScopeIn, request: Request, c: Caller = Depends(org_settings_caller)):
    """Make a backup now."""
    return _run(lambda: request.app.state.repo.make_backup(body.scope, "manual", c.whole))


@router.get("/files/{file_id}")
def download(file_id: str, request: Request, c: Caller = Depends(org_settings_caller)):
    """The encrypted file, to keep a copy somewhere else."""
    r = request.app.state.repo
    path, x = _run(lambda: r.backup_path(file_id))
    r.log(c.account.username, "backup downloaded", f"{x['scope']}, {file_id}", category="admin")
    return FileResponse(path, media_type="application/octet-stream", filename=path.name)


class TryIn(KeyIn):
    """The file to open, and whether accounts would be put back."""
    file: str = Field(pattern=r"^[0-9a-f]{16}$")
    accounts_too: bool = False


@router.post("/test")
def test(body: TryIn, request: Request, c: Caller = Depends(org_settings_caller)):
    """Open a backup with the recovery key and say what a restore would do. Changes nothing."""
    return _run(lambda: request.app.state.repo.try_backup(c.whole, body.file, body.recovery_key, body.accounts_too))


# ---- restore
class RestoreIn(BaseModel):
    """accounts_too: also put back sign-in methods and admin rights as they were."""
    file: str = Field(pattern=r"^[0-9a-f]{16}$")
    reason: str = Field(min_length=10, max_length=300)
    accounts_too: bool = False


@router.post("/restore")
def ask(body: RestoreIn, request: Request, c: Caller = Depends(fresh_caller)):
    """Ask for a restore. Another admin carries it out."""
    return {"id": _run(lambda: request.app.state.repo.ask_restore(c.whole, body.file, body.reason, body.accounts_too))["id"]}


@router.post("/restore/{request_id}/drop")
def drop(request_id: int, request: Request, c: Caller = Depends(org_settings_caller)):
    """Say no to a restore."""
    _run(lambda: request.app.state.repo.drop_restore(c.whole, request_id))
    return {"ok": True}


@router.post("/restore/{request_id}/run")
def restore(request_id: int, body: KeyIn, request: Request, c: Caller = Depends(fresh_caller)):
    """Carry out a restore that somebody else asked for. Everybody is signed out afterwards, this admin too."""
    st = request.app.state
    summary = _run(lambda: st.repo.restore_backup(c.whole, request_id, body.recovery_key))
    st.sessions.drop_all()
    st.quick.drop_all()
    st.key_sessions.drop_all()
    return summary
