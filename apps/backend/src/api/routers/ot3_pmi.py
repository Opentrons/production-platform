from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from modules.auth.dependencies import require_platform_access
from modules.auth.store import AuthUser
from modules.aging_workspace.store import workspace_store
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field
from typing import Literal

from core.google import GoogleDriverError
from modules.ot3_pmi.monitor import pmi_monitor
from modules.ot3_pmi.reports import DEFAULT_SOURCE, pmi_reports

router = APIRouter(prefix="/production/aging-validation/ot3-pmi", tags=["ot3-pmi"])


class MonitorMachine(BaseModel):
    ip: str = Field(min_length=7, max_length=15)
    name: str = Field(default="", max_length=120)
    enabled: bool = True
    report_sheet: str = Field(default="", max_length=100)
    spreadsheet_id: str = Field(pattern=r"^[A-Za-z0-9_-]{20,}$")


class StageBinding(BaseModel):
    mode: str = Field(max_length=32)
    session_id: str = Field(min_length=1, max_length=128)
    phase: str = Field(max_length=32)


@router.get("/dashboard")
async def dashboard(
    source: str = Query(DEFAULT_SOURCE, min_length=20, max_length=2048), refresh: bool = False
):
    try:
        return await run_in_threadpool(pmi_reports().load, source, refresh)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    except (GoogleDriverError, RuntimeError) as exc:
        raise HTTPException(502, str(exc)) from exc


@router.get("/trend")
async def trend(
    sheet_id: int, stage: str, source: str = Query(DEFAULT_SOURCE, min_length=20, max_length=2048)
):
    try:
        return await run_in_threadpool(pmi_reports().trend, source, sheet_id, stage)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    except (GoogleDriverError, RuntimeError) as exc:
        raise HTTPException(502, str(exc)) from exc


@router.get("/monitor")
def monitor():
    service = pmi_monitor()
    service.start()
    return service.store.public()


@router.put("/monitor/devices")
def configure(request: MonitorMachine):
    service = pmi_monitor()
    try:
        service.store.configure_machine(**request.model_dump())
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    workspace_store().event("ot3_pmi", "machine_configured", request.model_dump())
    service.start()
    return service.store.public()


@router.delete("/monitor/devices/{ip}")
def remove(ip: str):
    pmi_monitor().store.remove(ip)
    workspace_store().forget("ot3_pmi", ip)
    return pmi_monitor().store.public()


@router.post("/monitor/devices/{ip}/stage")
def bind_stage(ip: str, request: StageBinding):
    try:
        pmi_monitor().store.bind_stage(ip, request.mode, request.session_id, request.phase)
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc
    workspace_store().event("ot3_pmi", "stage_bound", dict(ip=ip, **request.model_dump()))
    return pmi_monitor().store.public()


@router.post("/uploads/review")
async def review_upload(
    source: str = Form(..., min_length=20, max_length=2048),
    sheet_id: int = Form(...),
    stage: str = Form(..., max_length=40),
    mode: str = Form(..., max_length=40),
    expected: int = Form(..., ge=1, le=1000000),
    file: UploadFile = File(...),
    user: AuthUser = Depends(require_platform_access),
):
    from modules.ot3_pmi.uploads import pmi_uploads, MAX_SIZE

    content = await file.read(MAX_SIZE + 1)
    try:
        return await run_in_threadpool(
            pmi_uploads().review,
            user.id,
            source,
            sheet_id,
            stage,
            mode,
            expected,
            content,
            file.filename or "data.csv",
        )
    except (ValueError, UnicodeError) as exc:
        raise HTTPException(422, str(exc)) from exc


@router.get("/uploads")
def uploads(user: AuthUser = Depends(require_platform_access)):
    from modules.ot3_pmi.uploads import pmi_uploads

    return pmi_uploads().list(user.id)


@router.post("/uploads/{identifier}/commit")
def commit_upload(identifier: str, user: AuthUser = Depends(require_platform_access)):
    from modules.ot3_pmi.uploads import pmi_uploads

    try:
        return pmi_uploads().commit(user.id, identifier)
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc


class RemoteReview(BaseModel):
    ip: str
    path: str = Field(max_length=2048)
    size: int = Field(gt=0, le=32 * 1024 * 1024)
    modified_at: int
    source: str = Field(min_length=20, max_length=2048)
    sheet_id: int
    stage: str = Field(max_length=40)
    mode: str = Field(max_length=40)
    expected: int = Field(ge=1, le=1000000)


@router.get("/files")
async def files(ip: str):
    from modules.ot3_pmi.uploads import machine_files

    try:
        return await run_in_threadpool(machine_files, ip)
    except Exception as exc:
        raise HTTPException(422, str(exc)) from exc


@router.post("/uploads/remote-review")
async def remote_review(request: RemoteReview, user: AuthUser = Depends(require_platform_access)):
    from modules.ot3_pmi.uploads import machine_files, pmi_uploads

    try:
        content = await run_in_threadpool(
            machine_files, request.ip, request.path, request.model_dump()
        )
        return await run_in_threadpool(
            pmi_uploads().review,
            user.id,
            request.source,
            request.sheet_id,
            request.stage,
            request.mode,
            request.expected,
            content,
            request.path,
        )
    except Exception as exc:
        raise HTTPException(422, str(exc)) from exc


@router.get("/uploads/targets")
def upload_targets(source: str = Query(DEFAULT_SOURCE, min_length=20, max_length=2048),
                   user: AuthUser = Depends(require_platform_access)):
    from modules.ot3_pmi.uploads import pmi_uploads
    try:
        return pmi_uploads().targets(source)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    except (GoogleDriverError, RuntimeError) as exc:
        raise HTTPException(502, str(exc)) from exc


@router.post("/uploads", status_code=202)
async def upload_csv(source: str = Form(..., min_length=20, max_length=2048),
                     sheet_id: int = Form(...), stage: str = Form(..., max_length=40),
                     mode: str = Form(..., max_length=40), file: UploadFile = File(...),
                     completed_at: str | None = Form(None, max_length=64),
                     next_mode: Literal["low_throughput", "high_throughput_1000"] | None = Form(None),
                     user: AuthUser = Depends(require_platform_access)):
    from modules.ot3_pmi.uploads import pmi_uploads, MAX_SIZE
    content = await file.read(MAX_SIZE + 1)
    try:
        return await run_in_threadpool(pmi_uploads().upload, user.id, source, sheet_id,
                                       stage, mode, content, file.filename or "data.csv", completed_at, next_mode)
    except (ValueError, UnicodeError) as exc:
        raise HTTPException(422, str(exc)) from exc


class RemoteUpload(BaseModel):
    ip: str
    path: str = Field(max_length=2048)
    size: int = Field(gt=0, le=32 * 1024 * 1024)
    modified_at: int
    source: str = Field(min_length=20, max_length=2048)
    sheet_id: int
    stage: str = Field(max_length=40)
    mode: str = Field(max_length=40)
    completed_at: str | None = Field(None, max_length=64)
    next_mode: Literal["low_throughput", "high_throughput_1000"] | None = None


@router.post("/uploads/remote", status_code=202)
async def upload_remote_csv(request: RemoteUpload, user: AuthUser = Depends(require_platform_access)):
    from modules.ot3_pmi.uploads import machine_files, pmi_uploads
    try:
        content = await run_in_threadpool(machine_files, request.ip, request.path, request.model_dump(), stable=False)
        return await run_in_threadpool(pmi_uploads().upload, user.id, request.source,
                                       request.sheet_id, request.stage, request.mode, content, request.path,
                                       request.completed_at, request.next_mode)
    except (ValueError, UnicodeError) as exc:
        raise HTTPException(422, str(exc)) from exc


class AutomaticUploadPolicy(BaseModel):
    enabled: bool


@router.get("/automation")
def automatic_uploads(user: AuthUser = Depends(require_platform_access)):
    from modules.ot3_pmi.automation import pmi_automation

    service = pmi_automation()
    service.start()
    return service.public()


@router.put("/automation/machines/{ip}")
def configure_automatic_uploads(
    ip: str, request: AutomaticUploadPolicy, user: AuthUser = Depends(require_platform_access)
):
    from modules.ot3_pmi.automation import pmi_automation

    try:
        result = pmi_automation().configure(user.id, ip, request.enabled)
        pmi_automation().start()
        return result
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc


@router.post("/automation/tasks/{identifier}/retry")
def retry_automatic_upload(identifier: str, user: AuthUser = Depends(require_platform_access)):
    from modules.ot3_pmi.automation import pmi_automation

    try:
        return pmi_automation().retry(identifier)
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc


class TrackedRun(BaseModel):
    request_key: str = Field(min_length=1, max_length=128)
    ips: list[str] = Field(min_length=1, max_length=16)
    mode: Literal["low_throughput", "high_throughput_1000"]
    phase: Literal["1/4 Lifetime", "1/2 Lifetime", "3/4 Lifetime", "1 Lifetime"]
    cycles: int = Field(ge=1, le=1000000)
    automatic: bool = False


@router.post("/automation/launch", status_code=202)
def launch_tracked_run(request: TrackedRun, user: AuthUser = Depends(require_platform_access)):
    from modules.ot3_pmi.automation import pmi_automation

    machines = {m["ip"]: m for m in pmi_monitor().store.public()["devices"]}
    selected = list(dict.fromkeys(request.ips))
    try:
        if any(
            ip not in machines
            or not machines[ip]["enabled"]
            or not machines[ip]["report_sheet"]
            or machines[ip]["association_conflict"]
            for ip in selected
        ):
            raise ValueError("configure_report_machine_first")
        service = pmi_automation()
        result = service.create(
            user.id,
            request.request_key,
            [machines[ip] for ip in selected],
            request.mode,
            request.phase,
            request.cycles,
            request.automatic,
        )
        service.start()
        return result
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc


@router.post("/automation/tasks/{identifier}/end")
def end_automatic_upload(identifier: str, user: AuthUser = Depends(require_platform_access)):
    from modules.ot3_pmi.automation import pmi_automation

    try:
        return pmi_automation().end(identifier)
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc
