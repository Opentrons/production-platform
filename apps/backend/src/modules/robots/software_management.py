"""Batch Flex software upgrades, progress tracking, and scheduled GitHub monitoring."""

from __future__ import annotations

import asyncio
import ipaddress
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

import requests

import core.config as setting
from core.database import mongodb
from core.logging import get_logger
from core.runtime_mode import is_simulating
from modules.robots import robots as robot_service
from modules.robots import software_release
from modules.robots import system_images

logger = get_logger(__name__)


def _simulate_upgrade() -> bool:
    return is_simulating() or setting.use_simulated_device_scan()

ACTIVE = {"queued", "running"}
BUSY_STATUS = {"running", "paused", "finishing"}
ROBOT_HEADERS = {"opentrons-version": "*", "Opentrons-Version": "3"}
INSTALL_RETRIES = 3
DOWNLOAD_TIMEOUT = (15, 120)
_LOCK = threading.RLock()
_JOBS: dict[str, dict] = {}
_LOADED = False
_WORKERS = ThreadPoolExecutor(max_workers=2, thread_name_prefix="software-upgrade")
_scheduler_task: asyncio.Task | None = None
_REMEMBERED_ROBOTS: dict[str, dict] = {}


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(value: datetime | None = None) -> str:
    return (value or _now()).isoformat()


def _collection(name: str):
    if setting.use_sqlite_persistence():
        from core.sqlite_store import get_platform_store

        return get_platform_store()[name]
    if mongodb.client is None and not mongodb.connect():
        raise RuntimeError("MongoDB connection is not available")
    collection = mongodb.get_database(setting.MESSAGE_COLLECTION)[name]
    collection.create_index("id", unique=True)
    return collection


def _jobs_collection():
    return _collection(setting.SOFTWARE_UPGRADE_JOB_COLLECTION)


def _schedules_collection():
    return _collection(setting.SOFTWARE_UPGRADE_SCHEDULE_COLLECTION)


def _save_job(job: dict) -> None:
    try:
        _jobs_collection().update_one({"id": job["id"]}, {"$set": job}, upsert=True)
    except Exception as exc:
        logger.warning("Software upgrade job could not be persisted: %s", exc)


def _load_jobs() -> None:
    global _LOADED
    with _LOCK:
        if _LOADED:
            return
        try:
            for doc in _jobs_collection().find({}, {"_id": 0}):
                if doc.get("status") in ACTIVE:
                    doc.update(
                        status="failed",
                        message="服务重启导致任务中断，请检查设备状态后重试",
                        finished_at=_iso(),
                    )
                    _save_job(doc)
                _JOBS[doc["id"]] = doc
        except Exception as exc:
            logger.warning("Software upgrade jobs could not be loaded: %s", exc)
        _LOADED = True


def _change_job(job_id: str, **values) -> dict:
    with _LOCK:
        job = _JOBS[job_id]
        job.update(values)
        job["updated_at"] = _iso()
        _save_job(job)
        return deepcopy(job)


def _update_robot_row(job_id: str, ip: str, **values) -> None:
    with _LOCK:
        job = _JOBS[job_id]
        robots = []
        for row in job.get("robots") or []:
            if row.get("ip") == ip:
                row = {**row, **values}
            robots.append(row)
        job["robots"] = robots
        job["updated_at"] = _iso()
        _save_job(job)


def list_jobs() -> list[dict]:
    _load_jobs()
    with _LOCK:
        ordered = sorted(_JOBS.values(), key=lambda item: item.get("created_at") or "", reverse=True)
        active = [job for job in ordered if job.get("status") in ACTIVE]
        recent = [job for job in ordered if job.get("status") not in ACTIVE][:50]
        return deepcopy(active + recent)


def get_job(job_id: str) -> dict:
    _load_jobs()
    with _LOCK:
        job = _JOBS.get(job_id)
        if not job:
            raise FileNotFoundError("升级任务不存在")
        return deepcopy(job)


def list_catalog(source: str = "local", channel: str = "release") -> dict:
    if is_simulating():
        images = [
            {"name": "ot3-system-9.1.2.zip", "version": "9.1.2", "channel": "release", "source": source, "label": "9.1.2"},
            {"name": "ot3-system-9.1.2-beta.1.zip", "version": "9.1.2-beta.1", "channel": "beta", "source": source, "label": "9.1.2-beta.1"},
            {"name": "ot3-system-8.8.0.zip", "version": "8.8.0", "channel": "release", "source": source, "label": "8.8.0"},
        ]
        if source == "github" and channel == "release":
            images = [item for item in images if item["channel"] == "release"]
        elif source == "github" and channel == "beta":
            images = [item for item in images if item["channel"] == "beta"]
        return {"source": source, "channel": channel, "images": images, "latest": images[0]["version"] if images else None}
    return software_release.list_catalog(source, channel)


def _usable_robot_name(name: Any, ip: str | None) -> str | None:
    text = str(name or "").strip()
    if not text or (ip and text == ip):
        return None
    return text


def _remember_robots(robots: list[dict] | None) -> None:
    for robot in robots or []:
        ip = str(robot.get("ip") or "").strip()
        if not ip:
            continue
        current = dict(_REMEMBERED_ROBOTS.get(ip) or {})
        name = _usable_robot_name(robot.get("name"), ip)
        if name:
            current["name"] = name
        version = robot.get("api_version") or robot.get("version")
        if version:
            current["api_version"] = version
        if current:
            current["ip"] = ip
            _REMEMBERED_ROBOTS[ip] = current


def _prefer_named_robot(current: dict | None, candidate: dict | None) -> dict:
    current = current or {}
    candidate = candidate or {}
    ip = str(candidate.get("ip") or current.get("ip") or "").strip()
    current_name = _usable_robot_name(current.get("name"), ip)
    candidate_name = _usable_robot_name(candidate.get("name"), ip)
    if candidate_name and not current_name:
        merged = {**current, **candidate}
    elif current_name and not candidate_name:
        merged = {**candidate, **current}
    else:
        merged = {**current, **candidate}
    if ip:
        merged["ip"] = ip
    return merged


def _index_scan_robots(result: dict | None, index: dict[str, dict]) -> None:
    for key in ("online_robots", "offline_robots", "abnormal_robots"):
        for robot in (result or {}).get(key) or []:
            ip = str(robot.get("ip") or "").strip()
            if ip:
                index[ip] = _prefer_named_robot(index.get(ip), robot)


def _scan_robot_index() -> dict[str, dict]:
    result = robot_service.load_robot_scan_cache(setting.ROBOT_HEALTH_PORT)
    index: dict[str, dict] = {}
    _index_scan_robots(result, index)
    _remember_robots(list(index.values()))
    return index


def _historical_robot_index() -> dict[str, dict]:
    index: dict[str, dict] = {}
    try:
        collection = robot_service.get_robot_scan_cache_collection()
        for doc in collection.find({}, {"_id": 0}):
            _index_scan_robots((doc or {}).get("result") or {}, index)
    except Exception as exc:
        logger.warning("Historical robot scan cache unavailable: %s", exc)
    _load_jobs()
    with _LOCK:
        jobs = sorted(_JOBS.values(), key=lambda item: item.get("created_at") or "")
        for job in jobs:
            for robot in job.get("robots") or []:
                ip = str(robot.get("ip") or "").strip()
                if ip:
                    index[ip] = _prefer_named_robot(index.get(ip), robot)
    for ip, robot in _REMEMBERED_ROBOTS.items():
        index[ip] = _prefer_named_robot(index.get(ip), robot)
    _remember_robots(list(index.values()))
    return index


def _probe_robot_identity(ip: str, port: int | None = None) -> dict:
    try:
        response = requests.get(
            f"http://{ip}:{int(port or setting.ROBOT_HEALTH_PORT)}/health",
            headers=ROBOT_HEADERS,
            timeout=4,
        )
        if response.status_code != 200:
            return {}
        data = response.json() or {}
        identity = {
            "ip": ip,
            "name": data.get("name") or data.get("robot_name"),
            "api_version": data.get("api_version") or data.get("opentrons_api_version") or data.get("server_version"),
        }
        _remember_robots([identity])
        return identity
    except Exception:
        return {}


def _first_usable_name(ip: str, *records: dict | None) -> str | None:
    for record in records:
        name = _usable_robot_name((record or {}).get("name"), ip)
        if name:
            return name
    return None


def _resolve_robot_record(ip: str, stored: dict | None = None, *, probe: bool = False, prefer_scan: bool = False) -> dict:
    stored = stored or {}
    scanned = _scan_robot_index().get(ip) or {}
    historical = _historical_robot_index().get(ip) or {}
    remembered = _REMEMBERED_ROBOTS.get(ip) or {}
    known_name = _first_usable_name(ip, stored, scanned, remembered, historical)
    probed = _probe_robot_identity(ip) if probe and not known_name else {}
    if prefer_scan:
        name = _first_usable_name(ip, scanned, probed, stored, remembered, historical) or ip
    else:
        name = _first_usable_name(ip, stored, scanned, probed, remembered, historical) or ip
    resolved = {
        "ip": ip,
        "name": name,
        "api_version": stored.get("api_version")
        or scanned.get("api_version")
        or scanned.get("version")
        or probed.get("api_version")
        or remembered.get("api_version")
        or historical.get("api_version")
        or historical.get("version"),
        "service_status": scanned.get("service_status") or stored.get("service_status"),
        "robot_model": scanned.get("robot_model") or scanned.get("robot_type") or stored.get("robot_model"),
        "serial_number": scanned.get("serial_number") or stored.get("serial_number"),
    }
    _remember_robots([resolved])
    return resolved


def _cached_online_robots() -> list[dict]:
    result = robot_service.load_robot_scan_cache(setting.ROBOT_HEALTH_PORT)
    robots = []
    for robot in result.get("online_robots") or []:
        ip = robot.get("ip")
        robots.append(
            {
                "ip": ip,
                "name": _usable_robot_name(robot.get("name"), ip) or ip,
                "api_version": robot.get("api_version") or robot.get("version"),
                "service_status": robot.get("service_status"),
                "robot_model": robot.get("robot_model") or robot.get("robot_type"),
                "serial_number": robot.get("serial_number"),
            }
        )
    return robots


def list_online_robots() -> dict:
    robots = _cached_online_robots()
    _remember_robots(robots)
    return {"robots": robots, "count": len(robots)}


def _robot_busy(ip: str, port: int) -> dict | None:
    try:
        response = requests.get(
            f"http://{ip}:{port}/runs?pageLength=20",
            headers=ROBOT_HEADERS,
            timeout=8,
        )
        if response.status_code != 200:
            return None
        for run in (response.json() or {}).get("data") or []:
            status = run.get("status")
            if run.get("current") or status in BUSY_STATUS:
                return {"run_id": run.get("id"), "status": status}
    except Exception:
        return None
    return None


def _ensure_image(source: str, image: dict) -> Path:
    name = str(image.get("name") or software_release.image_name_for(str(image.get("version") or "")))
    directory = system_images.image_directory()
    directory.mkdir(parents=True, exist_ok=True)
    destination = directory / name
    if destination.is_file() and not destination.is_symlink():
        return destination
    if source != "github":
        raise FileNotFoundError("本地镜像不存在")
    url = str(image.get("url") or "")
    if not url:
        raise ValueError("该版本没有可下载的系统镜像")
    temporary = directory / f".{name}.part"
    with requests.get(url, stream=True, timeout=DOWNLOAD_TIMEOUT) as response:
        response.raise_for_status()
        with temporary.open("wb") as output:
            for chunk in response.iter_content(1024 * 1024):
                output.write(chunk)
    system_images._validate_archive(temporary, name)
    temporary.replace(destination)
    return destination


def _wait_install_task(task_id: str, timeout: int = 3600) -> dict:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        for task in system_images.list_tasks():
            if task.get("id") == task_id:
                if task.get("status") not in ACTIVE:
                    return task
                break
        time.sleep(2)
    raise TimeoutError("等待设备升级结果超时")


def _run_job(job_id: str) -> None:
    job = get_job(job_id)
    try:
        _change_job(job_id, status="running", stage="preparing", message="准备镜像和设备")
        catalog = list_catalog(job["source"], job.get("channel") or "release")
        image = next((item for item in catalog.get("images") or [] if item.get("name") == job["image"] or item.get("version") == job["version"]), None)
        if image is None and job["source"] == "local":
            image = {"name": job["image"], "version": job["version"]}
        if image is None:
            raise FileNotFoundError("未找到所选镜像版本")
        if not _simulate_upgrade():
            _change_job(job_id, stage="downloading", message="下载或校验系统镜像")
            _ensure_image(job["source"], image)
        target_version = software_release.normalize_version(job["version"])
        for row in job.get("robots") or []:
            ip = row["ip"]
            current = row.get("api_version")
            if current and software_release.version_key(current) >= software_release.version_key(target_version):
                _update_robot_row(job_id, ip, status="skipped", stage="done", progress=100, message="当前版本已是目标版本或更新，已跳过")
                continue
            if not _simulate_upgrade():
                busy = _robot_busy(ip, int(job.get("port") or 31950))
                if busy:
                    _update_robot_row(job_id, ip, status="skipped", stage="done", progress=100, message="设备正在运行协议，已跳过")
                    continue
            _update_robot_row(job_id, ip, status="running", stage="installing", message="开始升级")
            if _simulate_upgrade():
                for progress in (20, 55, 80, 100):
                    time.sleep(0.2)
                    _update_robot_row(job_id, ip, progress=progress, message=f"模拟升级 {progress}%")
                _update_robot_row(
                    job_id,
                    ip,
                    status="success",
                    stage="done",
                    progress=100,
                    api_version=target_version,
                    message=f"升级完成: {target_version}",
                )
                continue
            try:
                tasks = system_images.create_install_tasks(
                    [ip],
                    job["image"],
                    int(job.get("port") or 31950),
                    retries=INSTALL_RETRIES,
                )
                task = _wait_install_task(tasks[0]["id"])
                _update_robot_row(
                    job_id,
                    ip,
                    status=task.get("status"),
                    stage=task.get("stage"),
                    progress=task.get("progress") if task.get("status") == "success" else task.get("progress") or 0,
                    message=task.get("message"),
                    task_id=task.get("id"),
                    logs=task.get("logs") or [],
                )
            except Exception as exc:
                _update_robot_row(job_id, ip, status="failed", stage="error", message=str(exc))
        latest = get_job(job_id)
        failed = [row for row in latest.get("robots") or [] if row.get("status") == "failed"]
        succeeded = [row for row in latest.get("robots") or [] if row.get("status") == "success"]
        skipped = [row for row in latest.get("robots") or [] if row.get("status") == "skipped"]
        status = "failed" if failed and not succeeded else "success"
        if failed and succeeded:
            status = "partial"
        _change_job(
            job_id,
            status=status,
            stage="done",
            finished_at=_iso(),
            message=f"完成 {len(succeeded)} 台，跳过 {len(skipped)} 台，失败 {len(failed)} 台",
        )
    except Exception as exc:
        logger.exception("Software upgrade job failed")
        _change_job(job_id, status="failed", stage="error", message=str(exc), finished_at=_iso())


def create_upgrade_job(
    ips: list[str],
    *,
    source: str,
    channel: str,
    image: str,
    version: str | None = None,
    port: int = 31950,
    trigger: str = "manual",
    schedule_id: str | None = None,
) -> dict:
    if source not in {"local", "github"}:
        raise ValueError("镜像来源必须是本地或 GitHub")
    if not ips:
        raise ValueError("请选择至少一台在线设备")
    targets = list(dict.fromkeys(str(ipaddress.ip_address(ip.strip())) for ip in ips))
    catalog = list_catalog(source, channel)
    selected = next(
        (
            item
            for item in catalog.get("images") or []
            if item.get("name") == image or item.get("version") == (version or image)
        ),
        None,
    )
    if selected is None and source == "local":
        selected = {"name": image, "version": software_release.normalize_version(version or image.replace("ot3-system-", "").replace(".zip", ""))}
        system_images.resolve_image(selected["name"])
    if selected is None:
        raise FileNotFoundError("未找到所选镜像版本")
    online = {robot["ip"]: robot for robot in list_online_robots()["robots"]}
    robots = []
    for ip in targets:
        stored = online.get(ip) or {}
        resolved = _resolve_robot_record(ip, stored, probe=not _usable_robot_name(stored.get("name"), ip))
        robots.append(
            {
                "ip": ip,
                "name": resolved.get("name") or ip,
                "api_version": resolved.get("api_version"),
                "status": "queued",
                "stage": "queued",
                "progress": 0,
                "message": "等待执行",
            }
        )
    job = {
        "id": uuid4().hex,
        "source": source,
        "channel": channel,
        "image": selected["name"],
        "version": selected["version"],
        "port": int(port),
        "trigger": trigger,
        "schedule_id": schedule_id,
        "status": "queued",
        "stage": "queued",
        "message": "等待执行",
        "robots": robots,
        "created_at": _iso(),
        "updated_at": _iso(),
        "finished_at": None,
    }
    _load_jobs()
    with _LOCK:
        _JOBS[job["id"]] = job
        _save_job(job)
    _WORKERS.submit(_run_job, job["id"])
    return deepcopy(job)


def _latest_channel_version(channel: str) -> str | None:
    try:
        catalog = list_catalog("github", channel or "release")
        latest = catalog.get("latest")
        return str(latest) if latest else None
    except Exception as exc:
        logger.warning("Latest software version unavailable for %s: %s", channel, exc)
        return None


def _enrich_schedule(schedule: dict, *, persist: bool = False) -> dict:
    robots = []
    changed = False
    for robot in schedule.get("robots") or []:
        ip = str(robot.get("ip") or "").strip()
        if not ip:
            continue
        known_name = _usable_robot_name(robot.get("name"), ip) or _first_usable_name(
            ip,
            _scan_robot_index().get(ip),
            _REMEMBERED_ROBOTS.get(ip),
            _historical_robot_index().get(ip),
        )
        resolved = _resolve_robot_record(ip, robot, probe=not known_name, prefer_scan=True)
        if resolved.get("name") != robot.get("name") or resolved.get("api_version") != robot.get("api_version"):
            changed = True
        robots.append(
            {
                "ip": ip,
                "name": resolved.get("name") or ip,
                "api_version": resolved.get("api_version"),
            }
        )
    schedule["robots"] = robots
    if not schedule.get("last_version"):
        latest = _latest_channel_version(str(schedule.get("channel") or "release"))
        if latest:
            schedule["last_version"] = latest
            changed = True
    if persist and changed and schedule.get("id"):
        schedule["updated_at"] = _iso()
        try:
            _schedules_collection().update_one({"id": schedule["id"]}, {"$set": schedule})
        except Exception as exc:
            logger.warning("Software upgrade schedule could not be updated: %s", exc)
    return schedule


def list_schedules() -> list[dict]:
    try:
        docs = list(_schedules_collection().find({}, {"_id": 0}))
    except Exception as exc:
        logger.warning("Software upgrade schedules unavailable: %s", exc)
        return []
    docs.sort(key=lambda item: item.get("created_at") or "", reverse=True)
    return [_enrich_schedule(doc, persist=True) for doc in docs]


def _next_run_at(interval: str, from_time: datetime | None = None) -> str:
    base = from_time or _now()
    delta = timedelta(days=7 if interval == "weekly" else 1)
    return _iso(base + delta)


def create_schedule(
    *,
    ips: list[str],
    channel: str,
    interval: str,
    enabled: bool = True,
    robots: list[dict] | None = None,
) -> dict:
    if channel not in {"release", "beta"}:
        raise ValueError("请选择 release 或 beta 通道")
    if interval not in {"daily", "weekly"}:
        raise ValueError("监控周期必须是每天或每周")
    if not ips:
        raise ValueError("请选择至少一台在线设备")
    targets = list(dict.fromkeys(str(ipaddress.ip_address(ip.strip())) for ip in ips))
    provided = {}
    for robot in robots or []:
        ip = str((robot or {}).get("ip") or "").strip()
        if not ip:
            continue
        provided[str(ipaddress.ip_address(ip))] = robot
    _remember_robots(list(provided.values()))
    online = {robot["ip"]: robot for robot in list_online_robots()["robots"]}
    resolved_robots = []
    for ip in targets:
        stored = {**(online.get(ip) or {}), **(provided.get(ip) or {})}
        resolved = _resolve_robot_record(
            ip,
            stored,
            probe=not _usable_robot_name(stored.get("name"), ip),
        )
        resolved_robots.append(
            {
                "ip": ip,
                "name": resolved.get("name") or ip,
                "api_version": resolved.get("api_version"),
            }
        )
    schedule = {
        "id": uuid4().hex,
        "channel": channel,
        "interval": interval,
        "enabled": bool(enabled),
        "robots": resolved_robots,
        "last_version": _latest_channel_version(channel),
        "last_run_at": None,
        "last_job_id": None,
        "last_error": None,
        "next_run_at": _iso(),
        "created_at": _iso(),
        "updated_at": _iso(),
    }
    _schedules_collection().update_one({"id": schedule["id"]}, {"$set": schedule}, upsert=True)
    return schedule


def delete_schedule(schedule_id: str) -> dict:
    result = _schedules_collection().delete_one({"id": schedule_id})
    deleted = bool(getattr(result, "deleted_count", 0))
    if not deleted:
        raise FileNotFoundError("自动升级任务不存在")
    return {"deleted": True, "id": schedule_id}


def set_schedule_enabled(schedule_id: str, enabled: bool) -> dict:
    collection = _schedules_collection()
    current = collection.find_one({"id": schedule_id}, {"_id": 0})
    if not current:
        raise FileNotFoundError("自动升级任务不存在")
    current["enabled"] = bool(enabled)
    current["updated_at"] = _iso()
    collection.update_one({"id": schedule_id}, {"$set": current})
    return current


def _due(schedule: dict) -> bool:
    if not schedule.get("enabled"):
        return False
    next_run = schedule.get("next_run_at")
    if not next_run:
        return True
    try:
        return datetime.fromisoformat(str(next_run)) <= _now()
    except ValueError:
        return True


def run_due_schedules() -> list[dict]:
    started = []
    for schedule in list_schedules():
        if not _due(schedule):
            continue
        try:
            catalog = list_catalog("github", schedule.get("channel") or "release")
            latest = catalog.get("latest")
            images = catalog.get("images") or []
            if not latest or not images:
                raise RuntimeError(catalog.get("github_error") or catalog.get("builds_error") or "未扫描到可用版本")
            target = images[0]
            ips = []
            online = {robot["ip"]: robot for robot in list_online_robots()["robots"]}
            for robot in schedule.get("robots") or []:
                ip = robot.get("ip")
                current = (online.get(ip) or {}).get("api_version") or robot.get("api_version")
                if ip and (not current or software_release.version_key(current) < software_release.version_key(latest)):
                    ips.append(ip)
            job = None
            if ips:
                job = create_upgrade_job(
                    ips,
                    source="github",
                    channel=schedule.get("channel") or "release",
                    image=target["name"],
                    version=target["version"],
                    trigger="schedule",
                    schedule_id=schedule["id"],
                )
            schedule.update(
                last_version=latest,
                last_run_at=_iso(),
                last_job_id=(job or {}).get("id"),
                last_error=None,
                next_run_at=_next_run_at(schedule.get("interval") or "daily"),
                updated_at=_iso(),
            )
            started.append({"schedule_id": schedule["id"], "job": job, "latest": latest})
        except Exception as exc:
            schedule.update(
                last_error=str(exc),
                last_run_at=_iso(),
                next_run_at=_next_run_at(schedule.get("interval") or "daily"),
                updated_at=_iso(),
            )
            logger.warning("Scheduled software upgrade failed: %s", exc)
        _schedules_collection().update_one({"id": schedule["id"]}, {"$set": schedule})
    return started


async def _scheduler_loop() -> None:
    while True:
        try:
            await asyncio.to_thread(run_due_schedules)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.warning("Software upgrade scheduler tick failed: %s", exc)
        await asyncio.sleep(15 * 60)


def start_software_upgrade_scheduler() -> None:
    global _scheduler_task
    if _scheduler_task is not None and not _scheduler_task.done():
        return
    _scheduler_task = asyncio.create_task(_scheduler_loop(), name="software-upgrade-scheduler")
    logger.info("Software upgrade scheduler started")


def stop_software_upgrade_scheduler() -> None:
    global _scheduler_task
    if _scheduler_task is not None:
        _scheduler_task.cancel()
        _scheduler_task = None
