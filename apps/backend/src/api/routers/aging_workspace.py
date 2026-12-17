from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from modules.auth.dependencies import require_platform_access
from modules.auth.store import AuthUser
from modules.aging_workspace.store import workspace_store
from modules.ot3_pmi.reports import DEFAULT_SOURCE

router = APIRouter(prefix="/production/aging-validation/workspace", tags=["aging-workspace"])
DEFAULTS = {
    "ot3_pmi": DEFAULT_SOURCE,
    "gripper": "https://docs.google.com/spreadsheets/d/1WML9W5WcihYv90N-KRRf9SQijPHiHSVR6vAoe2qlqLU/edit",
}


class SourceConfig(BaseModel):
    source: str = Field(min_length=20, max_length=2048)


def check_kind(kind):
    if kind not in DEFAULTS:
        raise HTTPException(422, "invalid_test_type")


@router.get("/config/{kind}")
def config(kind: str):
    check_kind(kind)
    return dict(source=workspace_store().source(kind, DEFAULTS[kind]))


@router.put("/config/{kind}")
def save_config(
    kind: str, request: SourceConfig, user: AuthUser = Depends(require_platform_access)
):
    check_kind(kind)
    from urllib.parse import urlparse
    import re

    source = request.source.strip()
    url = urlparse(source)
    if not re.fullmatch(r"[A-Za-z0-9_-]{20,}", source) and not (
        url.scheme == "https"
        and url.hostname == "docs.google.com"
        and re.match(r"^/spreadsheets/d/[A-Za-z0-9_-]+", url.path)
    ):
        raise HTTPException(422, "invalid_sheet_source")
    workspace_store().set_source(kind, source, user.id)
    return dict(source=source)


@router.get("/operations")
def operations(kind: str | None = None, user: AuthUser = Depends(require_platform_access)):
    if kind:
        check_kind(kind)
    from modules.ot3_pmi.monitor import pmi_monitor
    from modules.aging_validation.live_progress import live_monitor
    from core.config import DATA_DIR
    from pathlib import Path
    from modules.aging_validation.dashboard_cache import DashboardCache

    store = workspace_store()
    if kind in (None, "gripper"):
        store.observe("gripper", live_monitor().store.public()["devices"])
    if kind in (None, "ot3_pmi"):
        machines = pmi_monitor().store.public()["devices"]
        store.observe("ot3_pmi", machines)
        # Attention must remain available even when Google credentials are unavailable.
        cache = DashboardCache(Path(DATA_DIR) / "ot3_pmi_dashboard_cache.sqlite3")
        sources = {
            store.source("ot3_pmi", DEFAULT_SOURCE),
            *[m["spreadsheet_id"] for m in machines],
        }
        import re

        for source in sources:
            match = re.search(r"/d/([A-Za-z0-9_-]+)", source)
            sid = match[1] if match else source
            cached = cache.read(sid)
            if cached and cached["data"]:
                for device in cached["data"]["devices"]:
                    store.alert(
                        "ot3_pmi",
                        f"{sid}:{device['sheet_id']}",
                        "precision_failed",
                        device["precision"] == "FAIL",
                        dict(device=device["name"], source=sid, sheet_id=device["sheet_id"]),
                    )
    return store.read(user.id, kind)


@router.post("/alerts/{identifier}/acknowledge")
def acknowledge(identifier: str, user: AuthUser = Depends(require_platform_access)):
    workspace_store().acknowledge(identifier, user.id)
    return dict(success=True)
