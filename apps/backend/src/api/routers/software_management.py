from fastapi import APIRouter, HTTPException
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field

from modules.robots import software_management as service

router = APIRouter(prefix="/robots/software", tags=["software-management"])


class UpgradeRequest(BaseModel):
    ips: list[str] = Field(min_length=1, max_length=100)
    source: str = Field(pattern="^(local|github)$")
    channel: str = Field(default="release", pattern="^(release|beta)$")
    image: str = Field(min_length=1, max_length=200)
    version: str | None = Field(default=None, max_length=80)
    port: int = Field(default=31950, ge=1, le=65535)


class ScheduleRobotRequest(BaseModel):
    ip: str = Field(min_length=1, max_length=64)
    name: str | None = Field(default=None, max_length=120)
    api_version: str | None = Field(default=None, max_length=80)


class ScheduleRequest(BaseModel):
    ips: list[str] = Field(min_length=1, max_length=100)
    channel: str = Field(pattern="^(release|beta)$")
    interval: str = Field(pattern="^(daily|weekly)$")
    enabled: bool = True
    robots: list[ScheduleRobotRequest] = Field(default_factory=list, max_length=100)


class ScheduleEnableRequest(BaseModel):
    enabled: bool


async def _call(function, *args, **kwargs):
    try:
        return await run_in_threadpool(lambda: function(*args, **kwargs))
    except FileNotFoundError as exc:
        raise HTTPException(404, detail={"message": str(exc)}) from exc
    except ValueError as exc:
        raise HTTPException(400, detail={"message": str(exc)}) from exc
    except OSError as exc:
        raise HTTPException(503, detail={"message": str(exc)}) from exc


@router.get("/catalog")
async def catalog(source: str = "local", channel: str = "release"):
    if source not in {"local", "github"}:
        raise HTTPException(400, detail={"message": "镜像来源必须是本地或 GitHub"})
    if channel not in {"release", "beta"}:
        raise HTTPException(400, detail={"message": "版本通道必须是 release 或 beta"})
    return await _call(service.list_catalog, source, channel)


@router.get("/robots")
async def robots():
    return await _call(service.list_online_robots)


@router.get("/jobs")
async def jobs():
    return {"jobs": await _call(service.list_jobs)}


@router.get("/jobs/{job_id}")
async def job_detail(job_id: str):
    return await _call(service.get_job, job_id)


@router.post("/upgrade", status_code=202)
async def upgrade(request: UpgradeRequest):
    return await _call(
        service.create_upgrade_job,
        request.ips,
        source=request.source,
        channel=request.channel,
        image=request.image,
        version=request.version,
        port=request.port,
    )


@router.get("/schedules")
async def schedules():
    return {"schedules": await _call(service.list_schedules)}


@router.post("/schedules")
async def create_schedule(request: ScheduleRequest):
    return await _call(
        service.create_schedule,
        ips=request.ips,
        channel=request.channel,
        interval=request.interval,
        enabled=request.enabled,
        robots=[robot.model_dump() for robot in request.robots],
    )


@router.post("/schedules/{schedule_id}/enabled")
async def enable_schedule(schedule_id: str, request: ScheduleEnableRequest):
    return await _call(service.set_schedule_enabled, schedule_id, request.enabled)


@router.delete("/schedules/{schedule_id}")
async def delete_schedule(schedule_id: str):
    return await _call(service.delete_schedule, schedule_id)
