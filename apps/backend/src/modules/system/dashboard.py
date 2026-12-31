"""Homepage dashboard summaries for production, version, and tool modules."""

from __future__ import annotations

from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
import math
import os
import resource
import subprocess
import sys
import time
from typing import Any
from zoneinfo import ZoneInfo

import core.config as setting
from core.database import mongodb
from core.logging import get_logger
from core.persistence import get_document_collection
from core.sqlite_store import get_platform_store
from modules.auth.dependencies import get_auth_service
from modules.auth.permissions import ACCESS_MODULES, merge_permissions, role_has_module
from modules.auth.store import AuthUser
from modules.bridge_tokens.runtime import bridge_token_service
from modules.duro.runtime import duro_service
from modules.duro.version_settings import apply_catalog_settings
from modules.ecn.runtime import ecn_monitor_service
from modules.robots import robots as robot_service
from modules.robots import software_management
from modules.robots import version_records
from modules.system import health as health_service
from modules.uploads import upload_records as upload_record_service


logger = get_logger(__name__)
DAILY_USAGE_COLLECTION = "bridge_token_daily_usage"


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _timezone() -> ZoneInfo:
    name = str(getattr(setting, "BRIDGEFLOODS_TIMEZONE", "") or "Asia/Shanghai")
    try:
        return ZoneInfo(name)
    except Exception:
        return ZoneInfo("Asia/Shanghai")


def _today() -> str:
    return datetime.now(_timezone()).date().isoformat()


def _user_modules(user: AuthUser) -> set[str]:
    permissions = merge_permissions(get_auth_service().store.get_role_permissions())
    if user.role == "admin":
        return set(ACCESS_MODULES)
    return {
        module
        for module in ACCESS_MODULES
        if role_has_module(permissions, user.role, module)
    }


def _section_error(exc: Exception) -> dict[str, str]:
    logger.warning("Dashboard section failed: %s", exc)
    return {"error": str(exc)}


def _success_rate(success: int, finished: int) -> float:
    if finished <= 0:
        return 0.0
    return round((success / finished) * 100, 1)


UPLOAD_TREND_DAYS = 30
UPLOAD_TREND_PRODUCT_LIMIT = 4
UPLOAD_TREND_OTHER = "__other__"


def _record_local_date(record: dict[str, Any]) -> str | None:
    raw = record.get("request_started_at") or record.get("created_at")
    if raw is None:
        return None
    parsed: datetime | None
    if isinstance(raw, datetime):
        parsed = raw
    else:
        try:
            parsed = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
        except ValueError:
            return None
    tz = _timezone()
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=tz)
    return parsed.astimezone(tz).date().isoformat()


def _trend_days(end_date: str, days: int = UPLOAD_TREND_DAYS) -> list[str]:
    end = datetime.fromisoformat(end_date).date()
    start = end - timedelta(days=days - 1)
    return [(start + timedelta(days=offset)).isoformat() for offset in range(days)]


def _upload_counts(records: list[dict[str, Any]]) -> dict[str, Any]:
    usable = [record for record in records if not upload_record_service.is_notification_only(record)]
    total = len(usable)
    running = sum(1 for record in usable if record.get("status") in upload_record_service.ACTIVE_UPLOAD_STATUSES)
    success = sum(
        1
        for record in usable
        if record.get("status") not in upload_record_service.ACTIVE_UPLOAD_STATUSES
        and upload_record_service.upload_succeeded(record)
    )
    finished = total - running
    failed = finished - success
    return {
        "total": total,
        "success": success,
        "failed": failed,
        "running": running,
        "success_rate": _success_rate(success, finished),
    }


def summarize_upload_product_trend(
    days: int = UPLOAD_TREND_DAYS,
    records: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    end_date = _today()
    labels = _trend_days(end_date, days)
    start_date = labels[0]
    if records is None:
        records = upload_record_service.list_upload_records(start_date=start_date, end_date=end_date)
    day_index = {day: index for index, day in enumerate(labels)}
    counts: dict[str, list[int]] = defaultdict(lambda: [0] * len(labels))
    totals = [0] * len(labels)

    for record in records:
        if upload_record_service.is_notification_only(record):
            continue
        model = upload_record_service.resolve_record_model(record)
        if not upload_record_service.is_valid_product_model(model):
            continue
        day = _record_local_date(record)
        if day not in day_index:
            continue
        index = day_index[day]
        counts[model][index] += 1
        totals[index] += 1

    ranked = sorted(counts.items(), key=lambda item: (-sum(item[1]), item[0]))
    selected = ranked[:UPLOAD_TREND_PRODUCT_LIMIT]
    leftover = ranked[UPLOAD_TREND_PRODUCT_LIMIT:]
    if leftover:
        other = [0] * len(labels)
        for _, series in leftover:
            for index, value in enumerate(series):
                other[index] += value
        selected.append((UPLOAD_TREND_OTHER, other))

    month_total = sum(totals)
    products = []
    for model, series in selected:
        total = sum(series)
        products.append(
            {
                "model": model,
                "total": total,
                "share": round((total / month_total) * 100, 1) if month_total else 0.0,
                "daily_count": series,
                "daily_share": [
                    round((value / totals[index]) * 100, 1) if totals[index] else 0.0
                    for index, value in enumerate(series)
                ],
            }
        )

    return {
        "start_date": start_date,
        "end_date": end_date,
        "days": labels,
        "daily_total": totals,
        "products": products,
    }


def summarize_uploads() -> dict[str, Any]:
    today = _today()
    records = upload_record_service.list_upload_records()
    overall = _upload_counts(records)
    today_records = [record for record in records if _record_local_date(record) == today]
    today_stats = _upload_counts(today_records)
    try:
        product_trend = summarize_upload_product_trend(records=records)
    except Exception as exc:
        logger.warning("Upload product trend unavailable: %s", exc)
        product_trend = {
            "start_date": None,
            "end_date": today,
            "days": _trend_days(today),
            "daily_total": [0] * UPLOAD_TREND_DAYS,
            "products": [],
            "error": str(exc),
        }
    return {
        "total": int(overall.get("total") or 0),
        "success": int(overall.get("success") or 0),
        "failed": int(overall.get("failed") or 0),
        "running": int(overall.get("running") or 0),
        "success_rate": float(overall.get("success_rate") or 0),
        "today_total": int(today_stats.get("total") or 0),
        "today_success": int(today_stats.get("success") or 0),
        "today_failed": int(today_stats.get("failed") or 0),
        "today_success_rate": float(today_stats.get("success_rate") or 0),
        "product_trend": product_trend,
        "error": None,
    }


def summarize_devices() -> dict[str, Any]:
    scan = robot_service.load_robot_scan_cache(setting.ROBOT_HEALTH_PORT)
    return {
        "total": int(scan.get("total") or 0),
        "online": int(scan.get("online_count") or 0),
        "offline": int(scan.get("offline_count") or 0),
        "abnormal": int(scan.get("abnormal_count") or 0),
        "refreshing": bool(scan.get("refreshing")),
        "cached_at": scan.get("cached_at"),
        "error": scan.get("last_error"),
    }


def summarize_software() -> dict[str, Any]:
    robots = software_management.list_online_robots().get("robots") or []
    versions = Counter(str(robot.get("api_version") or "未知") for robot in robots)
    jobs = software_management.list_jobs()
    schedules = software_management.list_schedules()
    return {
        "online": len(robots),
        "versions": [
            {"version": version, "count": count}
            for version, count in versions.most_common()
        ],
        "active_jobs": sum(1 for job in jobs if job.get("status") in software_management.ACTIVE),
        "failed_jobs": sum(1 for job in jobs if job.get("status") == "failed"),
        "enabled_schedules": sum(1 for schedule in schedules if schedule.get("enabled")),
    }


def summarize_bom() -> dict[str, Any]:
    collection = version_records._get_collection()
    records = 0
    checks = 0
    passed = 0
    failed = 0
    pending = 0
    na_count = 0
    alerts = 0
    for document in collection.find({}, {"tests": 1, "alert_count": 1}):
        records += 1
        alerts += int(document.get("alert_count") or 0)
        tests = document.get("tests") if isinstance(document.get("tests"), dict) else {}
        for entry in tests.values():
            if not isinstance(entry, dict):
                continue
            checks += 1
            status = str(entry.get("comparison_status") or "").upper()
            if status == "PASS":
                passed += 1
            elif status == "FAIL":
                failed += 1
            elif status == "N/A":
                na_count += 1
            else:
                pending += 1
    return {
        "records": records,
        "checks": checks,
        "passed": passed,
        "failed": failed,
        "pending": pending,
        "na": na_count,
        "alerts": alerts,
    }


def summarize_test_versions() -> dict[str, Any]:
    catalog = apply_catalog_settings(duro_service.get_version_catalog(refresh=False))
    enabled = 0
    disabled = 0
    updated = 0
    missing_commit = 0
    for group in catalog.groups:
        for child in group.children:
            if child.comparison_enabled:
                enabled += 1
            else:
                disabled += 1
            if child.updated:
                updated += 1
            if not (child.test_commit_id or child.test_commit_hash):
                missing_commit += 1
    return {
        "products_scanned": catalog.products_scanned,
        "matched_products": catalog.matched_products,
        "parent_menus": catalog.parent_menu_count,
        "components": catalog.child_component_count,
        "comparison_enabled": enabled,
        "comparison_disabled": disabled,
        "updated": updated,
        "missing_commit": missing_commit,
        "cached": catalog.cached,
    }


def _daily_usage_collection():
    if setting.use_sqlite_persistence():
        from core.sqlite_store import get_platform_store

        return get_platform_store()[DAILY_USAGE_COLLECTION]
    if mongodb.client is None and not mongodb.connect():
        raise RuntimeError("MongoDB connection is not available")
    collection = mongodb.get_database(setting.MESSAGE_COLLECTION)[DAILY_USAGE_COLLECTION]
    collection.create_index([("username", 1), ("date", 1)], unique=True)
    return collection


def _today_token_used(username: str, used: float) -> float:
    today = _today()
    collection = _daily_usage_collection()
    selector = {"username": username, "date": today}
    document = collection.find_one(selector)
    if not document:
        collection.update_one(
            selector,
            {"$set": {"username": username, "date": today, "used": used, "updated_at": _now().isoformat()}},
            upsert=True,
        )
        return 0.0
    baseline = float(document.get("used") or 0)
    if used < baseline:
        collection.update_one(selector, {"$set": {"used": used, "updated_at": _now().isoformat()}})
        return 0.0
    return round(max(0.0, used - baseline), 4)


def summarize_bridge_tokens(user: AuthUser) -> dict[str, Any]:
    dashboard = bridge_token_service.current_user_dashboard(user, refresh=False)
    used = float(dashboard.total_used or 0)
    today_used = 0.0
    try:
        today_used = _today_token_used(user.username, used)
    except Exception as exc:
        logger.warning("Bridge token daily usage unavailable: %s", exc)
    return {
        "configured": dashboard.configured,
        "linked": dashboard.linked,
        "live": dashboard.live,
        "remaining": dashboard.total_remaining,
        "quota": dashboard.total_quota,
        "used": used,
        "today_used": today_used,
        "refreshed_at": dashboard.refreshed_at.isoformat() if dashboard.refreshed_at else None,
        "error": dashboard.error,
    }


def summarize_engineering() -> dict[str, Any]:
    return dict(ecn_monitor_service.summary())


def _health_tone(status: str | None) -> str:
    value = str(status or "").lower()
    if value in {"running", "healthy", "ok", "normal"}:
        return "ok"
    if value in {"unknown", "degraded", ""}:
        return "warn"
    return "error"


def _sample_process_resources() -> dict[str, float]:
    cpu_percent = 0.0
    memory_mb = 0.0
    try:
        result = subprocess.run(
            ["ps", "-p", str(os.getpid()), "-o", "%cpu=,rss="],
            capture_output=True,
            text=True,
            timeout=2,
            check=False,
        )
        parts = result.stdout.split()
        if len(parts) >= 2:
            cpu_percent = max(0.0, float(parts[0]))
            memory_mb = max(0.0, float(parts[1]) / 1024)
    except Exception:
        usage = resource.getrusage(resource.RUSAGE_SELF)
        rss = float(usage.ru_maxrss)
        memory_mb = rss / (1024 * 1024) if sys.platform == "darwin" else rss / 1024

    memory_percent = 0.0
    try:
        if sys.platform == "darwin":
            total = subprocess.run(
                ["sysctl", "-n", "hw.memsize"],
                capture_output=True,
                text=True,
                timeout=2,
                check=False,
            )
            total_bytes = float(total.stdout.strip() or 0)
        else:
            total_bytes = 0.0
            with open("/proc/meminfo", encoding="utf-8") as handle:
                for line in handle:
                    if line.startswith("MemTotal:"):
                        total_bytes = float(line.split()[1]) * 1024
                        break
        if total_bytes > 0:
            memory_percent = round((memory_mb * 1024 * 1024 / total_bytes) * 100, 1)
    except Exception:
        memory_percent = 0.0

    return {
        "cpu_percent": round(cpu_percent, 1),
        "memory_mb": round(memory_mb, 1),
        "memory_percent": memory_percent,
    }


def _collection_weight(collection: Any) -> int:
    try:
        count = getattr(collection, "count_documents", None)
        if callable(count):
            return max(0, int(count({})))
        return max(0, len(list(collection.find({}))))
    except Exception:
        return 0


def _cached_collection_weight(name: str) -> tuple[str, int]:
    if not setting.use_sqlite_persistence() and mongodb.client is None:
        return "warn", 0
    try:
        return "ok", _collection_weight(get_document_collection(name))
    except Exception:
        return "warn", 0


def _scan_function(scanner) -> tuple[str, float, int, str | None]:
    started = time.perf_counter()
    try:
        tone, weight = scanner()
        elapsed_ms = round((time.perf_counter() - started) * 1000, 2)
        return tone, elapsed_ms, int(weight or 0), None
    except Exception as exc:
        elapsed_ms = round((time.perf_counter() - started) * 1000, 2)
        return "error", elapsed_ms, 0, str(exc)


def summarize_system_health() -> dict[str, Any]:
    cached = health_service.get_cached_health_status()
    services = cached.get("services") if isinstance(cached.get("services"), dict) else {}
    process = _sample_process_resources()

    def scan_system() -> tuple[str, int]:
        tone = _health_tone((services.get("system_service") or {}).get("status"))
        return tone, 8

    def scan_database() -> tuple[str, int]:
        if setting.use_sqlite_persistence():
            get_platform_store()[setting.SYSTEM_HEALTH_COLLECTION].find_one({})
            return "ok", 6
        if mongodb.client is None:
            return "error", 0
        mongodb.client.admin.command("ping")
        return "ok", 6

    def scan_uploads() -> tuple[str, int]:
        google_tone = _health_tone((services.get("google_drive") or {}).get("status"))
        store_tone, weight = _cached_collection_weight(setting.DATA_UPLOAD_RECORD_COLLECTION)
        tone = google_tone if store_tone == "ok" else ("error" if google_tone == "error" else store_tone)
        return tone, weight

    def scan_devices() -> tuple[str, int]:
        if not setting.use_sqlite_persistence() and mongodb.client is None:
            return "warn", 0
        scan = robot_service.load_robot_scan_cache(setting.ROBOT_HEALTH_PORT)
        tone = "error" if scan.get("last_error") else "ok"
        if scan.get("refreshing"):
            tone = "warn" if tone == "ok" else tone
        return tone, int(scan.get("total") or 0)

    def scan_versions() -> tuple[str, int]:
        return _cached_collection_weight(setting.ROBOT_VERSION_RECORD_COLLECTION)

    def scan_engineering() -> tuple[str, int]:
        slack_tone = _health_tone((services.get("slack") or {}).get("status"))
        store_tone, weight = _cached_collection_weight("ecn_risk_scan_results")
        tone = slack_tone if store_tone == "ok" else ("error" if slack_tone == "error" else store_tone)
        return tone, weight

    scanners = (
        ("system", scan_system),
        ("database", scan_database),
        ("uploads", scan_uploads),
        ("devices", scan_devices),
        ("versions", scan_versions),
        ("engineering", scan_engineering),
    )

    functions = []
    for function_id, scanner in scanners:
        tone, elapsed_ms, weight, error = _scan_function(scanner)
        functions.append(
            {
                "id": function_id,
                "health": tone,
                "elapsed_ms": elapsed_ms,
                "weight": weight,
                "resource_units": round(8.0 + elapsed_ms + (8.0 * math.log1p(max(weight, 0))), 2),
                "error": error,
            }
        )

    total_units = sum(item["resource_units"] for item in functions) or 1.0
    for item in functions:
        item["resource_share"] = round((item["resource_units"] / total_units) * 100, 1)
    if functions:
        drift = round(100.0 - sum(item["resource_share"] for item in functions), 1)
        functions[-1]["resource_share"] = round(functions[-1]["resource_share"] + drift, 1)

    healthy = sum(1 for item in functions if item["health"] == "ok")
    if any(item["health"] == "error" for item in functions):
        status = "error"
    elif any(item["health"] == "warn" for item in functions):
        status = "warn"
    else:
        status = "ok"

    return {
        "status": status,
        "healthy": healthy,
        "total": len(functions),
        "cpu_percent": process["cpu_percent"],
        "memory_mb": process["memory_mb"],
        "memory_percent": process["memory_percent"],
        "checked_at": cached.get("checked_at"),
        "functions": functions,
    }


RISK_LEVELS = ("L", "M", "H", "C")


def _risk_level(score: float) -> str:
    if score >= 75:
        return "C"
    if score >= 50:
        return "H"
    if score >= 25:
        return "M"
    return "L"


def _clamp_risk(value: float) -> float:
    return round(max(0.0, min(100.0, float(value))), 1)


def _risk_from_utilization(percent: float, warn: float, high: float, crit: float) -> float:
    value = max(0.0, float(percent))
    if value >= crit:
        span = max(1.0, 100.0 - crit)
        return _clamp_risk(75.0 + ((value - crit) / span) * 25.0)
    if value >= high:
        return _clamp_risk(50.0 + ((value - high) / max(1.0, crit - high)) * 25.0)
    if value >= warn:
        return _clamp_risk(25.0 + ((value - warn) / max(1.0, high - warn)) * 25.0)
    return _clamp_risk((value / max(warn, 1.0)) * 24.0)


def _count_documents(name: str, query: dict[str, Any] | None = None) -> int:
    if not setting.use_sqlite_persistence() and mongodb.client is None:
        return 0
    try:
        collection = get_document_collection(name)
        count = getattr(collection, "count_documents", None)
        if callable(count):
            return max(0, int(count(query or {})))
        return max(0, len(list(collection.find(query or {}))))
    except Exception:
        return 0


def _sample_host_memory_percent() -> float:
    try:
        if sys.platform == "darwin":
            total = subprocess.run(
                ["sysctl", "-n", "hw.memsize"],
                capture_output=True,
                text=True,
                timeout=2,
                check=False,
            )
            total_bytes = float(total.stdout.strip() or 0)
            vm = subprocess.run(
                ["vm_stat"],
                capture_output=True,
                text=True,
                timeout=2,
                check=False,
            )
            page_size = 4096
            pages = {"free": 0.0, "inactive": 0.0, "speculative": 0.0, "purgeable": 0.0}
            for line in vm.stdout.splitlines():
                if "page size of" in line:
                    digits = "".join(ch for ch in line if ch.isdigit())
                    page_size = int(digits or page_size)
                    continue
                for key in pages:
                    if key in line.lower():
                        digits = "".join(ch for ch in line.split(":")[-1] if ch.isdigit())
                        pages[key] = float(digits or 0)
                        break
            available = (pages["free"] + pages["inactive"] + pages["speculative"] + pages["purgeable"]) * page_size
            if total_bytes > 0:
                return _clamp_risk((1.0 - (available / total_bytes)) * 100)
        total_bytes = 0.0
        available_bytes = 0.0
        with open("/proc/meminfo", encoding="utf-8") as handle:
            for line in handle:
                if line.startswith("MemTotal:"):
                    total_bytes = float(line.split()[1]) * 1024
                elif line.startswith("MemAvailable:"):
                    available_bytes = float(line.split()[1]) * 1024
        if total_bytes > 0:
            return _clamp_risk((1.0 - (available_bytes / total_bytes)) * 100)
    except Exception:
        return 0.0
    return 0.0


def _sample_disk_usage() -> tuple[float, float]:
    try:
        stats = os.statvfs("/")
        total = float(stats.f_blocks * stats.f_frsize)
        free = float(stats.f_bavail * stats.f_frsize)
        if total > 0:
            return _clamp_risk((1.0 - (free / total)) * 100), round(free / (1024 ** 3), 1)
    except Exception:
        return 0.0, 0.0
    return 0.0, 0.0


def _sample_database_latency_ms() -> tuple[str, float]:
    started = time.perf_counter()
    try:
        if setting.use_sqlite_persistence():
            get_platform_store()[setting.SYSTEM_HEALTH_COLLECTION].find_one({})
            return "ok", round((time.perf_counter() - started) * 1000, 2)
        if mongodb.client is None:
            return "error", 0.0
        mongodb.client.admin.command("ping")
        return "ok", round((time.perf_counter() - started) * 1000, 2)
    except Exception:
        return "error", round((time.perf_counter() - started) * 1000, 2)


def summarize_system_risk(user: AuthUser) -> dict[str, Any]:
    cached = health_service.get_cached_health_status()
    services = cached.get("services") if isinstance(cached.get("services"), dict) else {}
    process = _sample_process_resources()
    host_memory = _sample_host_memory_percent()
    disk_percent, disk_free_gb = _sample_disk_usage()
    db_tone, db_latency_ms = _sample_database_latency_ms()
    modules = _user_modules(user)

    account_score = 6.0
    if getattr(user, "disabled", False):
        account_score = 100.0
    elif not str(getattr(user, "role", "") or "").strip():
        account_score = 72.0
    elif not modules:
        account_score = 48.0

    upload_total = _count_documents(setting.DATA_UPLOAD_RECORD_COLLECTION)
    upload_failed = _count_documents(setting.DATA_UPLOAD_RECORD_COLLECTION, {"status": "failed"})
    upload_running = sum(
        _count_documents(setting.DATA_UPLOAD_RECORD_COLLECTION, {"status": status})
        for status in upload_record_service.ACTIVE_UPLOAD_STATUSES
    )
    fail_rate = (upload_failed / upload_total) if upload_total else 0.0
    usage_score = _clamp_risk((fail_rate * 70.0) + min(30.0, upload_running * 4.0))

    try:
        cpu_count = max(1, os.cpu_count() or 1)
        load_ratio = (os.getloadavg()[0] / cpu_count) * 100
    except Exception:
        load_ratio = process["cpu_percent"]
    cpu_load = max(process["cpu_percent"], load_ratio)
    cpu_score = _risk_from_utilization(cpu_load, warn=70.0, high=85.0, crit=95.0)

    memory_score = _risk_from_utilization(host_memory, warn=82.0, high=90.0, crit=96.0)

    scan = {}
    if setting.use_sqlite_persistence() or mongodb.client is not None:
        try:
            scan = robot_service.load_robot_scan_cache(setting.ROBOT_HEALTH_PORT)
        except Exception:
            scan = {"last_error": "scan cache unavailable", "total": 0, "offline_count": 0, "abnormal_count": 0}
    device_total = int(scan.get("total") or 0)
    device_offline = int(scan.get("offline_count") or 0)
    device_abnormal = int(scan.get("abnormal_count") or 0)
    device_bad = device_offline + device_abnormal
    latency_score = 8.0
    if db_tone != "ok":
        latency_score = 92.0
    elif db_latency_ms >= 400:
        latency_score = 88.0
    elif db_latency_ms >= 150:
        latency_score = 64.0
    elif db_latency_ms >= 50:
        latency_score = 36.0
    if scan.get("last_error"):
        latency_score = max(latency_score, 58.0)
    latency_score = _clamp_risk(latency_score)
    if scan.get("last_error"):
        device_score = 78.0
    elif device_total:
        device_score = _clamp_risk(((device_abnormal / device_total) * 90.0) + ((device_offline / device_total) * 52.0))
    else:
        device_score = 8.0

    google_tone = _health_tone((services.get("google_drive") or {}).get("status"))
    slack_tone = _health_tone((services.get("slack") or {}).get("status"))
    system_tone = _health_tone((services.get("system_service") or {}).get("status"))
    integration_score = 8.0
    for tone in (google_tone, slack_tone, system_tone):
        if tone == "error":
            integration_score = max(integration_score, 86.0)
        elif tone == "warn":
            integration_score = max(integration_score, 42.0)

    storage_score = _risk_from_utilization(disk_percent, warn=85.0, high=93.0, crit=97.0)
    if disk_free_gb and disk_free_gb < 8:
        storage_score = max(storage_score, 88.0)
    elif disk_free_gb and disk_free_gb < 20:
        storage_score = max(storage_score, 62.0)
    elif disk_free_gb and disk_free_gb < 40:
        storage_score = max(storage_score, 36.0)
    database_score = 8.0 if db_tone == "ok" else 94.0
    if db_latency_ms >= 150:
        database_score = max(database_score, 58.0)

    factors = [
        {"id": "account", "score": _clamp_risk(account_score), "value": getattr(user, "role", "") or ""},
        {"id": "usage", "score": usage_score, "value": f"{upload_failed}/{upload_total}"},
        {"id": "cpu", "score": cpu_score, "value": f"{round(cpu_load, 1)}%"},
        {"id": "memory", "score": memory_score, "value": f"{host_memory}%"},
        {"id": "network", "score": latency_score, "value": f"{db_latency_ms} ms"},
        {"id": "devices", "score": device_score, "value": f"{device_bad}/{device_total}"},
        {"id": "database", "score": _clamp_risk(database_score), "value": f"{db_latency_ms} ms"},
        {"id": "storage", "score": _clamp_risk(storage_score), "value": f"{disk_free_gb} GB"},
        {"id": "integrations", "score": _clamp_risk(integration_score), "value": cached.get("checked_at") or ""},
    ]
    for item in factors:
        item["level"] = _risk_level(item["score"])

    weights = {
        "account": 1.1,
        "usage": 1.0,
        "cpu": 1.3,
        "memory": 1.4,
        "network": 1.4,
        "devices": 1.1,
        "database": 1.5,
        "storage": 1.1,
        "integrations": 1.2,
    }
    weighted = sum(item["score"] * weights[item["id"]] for item in factors)
    weight_total = sum(weights.values()) or 1.0
    overall = _clamp_risk(weighted / weight_total)
    if any(item["level"] == "C" for item in factors):
        overall = max(overall, 75.0)
    elif any(item["level"] == "H" for item in factors):
        overall = max(overall, 50.0)

    counts = {level: 0 for level in RISK_LEVELS}
    for item in factors:
        counts[item["level"]] += 1
    total_factors = len(factors) or 1
    levels = []
    for level in RISK_LEVELS:
        levels.append(
            {
                "id": level,
                "count": counts[level],
                "share": round((counts[level] / total_factors) * 100, 1),
            }
        )
    if levels:
        drift = round(100.0 - sum(item["share"] for item in levels), 1)
        levels[-1]["share"] = round(levels[-1]["share"] + drift, 1)

    overall_level = _risk_level(overall)
    status = "error" if overall_level == "C" else "warn" if overall_level in {"H", "M"} else "ok"
    return {
        "status": status,
        "overall": overall,
        "level": overall_level,
        "cpu_percent": process["cpu_percent"],
        "memory_percent": host_memory,
        "disk_percent": disk_percent,
        "latency_ms": db_latency_ms,
        "checked_at": cached.get("checked_at"),
        "levels": levels,
        "factors": factors,
    }


def build_dashboard_summary(user: AuthUser) -> dict[str, Any]:
    modules = _user_modules(user)
    payload: dict[str, Any] = {
        "generated_at": _now().isoformat(),
        "modules": sorted(modules),
    }

    try:
        payload["system_health"] = summarize_system_health()
    except Exception as exc:
        payload["system_health"] = _section_error(exc)

    try:
        payload["system_risk"] = summarize_system_risk(user)
    except Exception as exc:
        payload["system_risk"] = _section_error(exc)

    if "product_line_tests" in modules:
        try:
            payload["uploads"] = summarize_uploads()
        except Exception as exc:
            payload["uploads"] = _section_error(exc)
        try:
            payload["devices"] = summarize_devices()
        except Exception as exc:
            payload["devices"] = _section_error(exc)
        try:
            payload["software"] = summarize_software()
        except Exception as exc:
            payload["software"] = _section_error(exc)

    if "versions" in modules:
        try:
            payload["bom"] = summarize_bom()
        except Exception as exc:
            payload["bom"] = _section_error(exc)
        try:
            payload["test_versions"] = summarize_test_versions()
        except Exception as exc:
            payload["test_versions"] = _section_error(exc)

    if "engineering_changes" in modules:
        try:
            payload["engineering"] = summarize_engineering()
        except Exception as exc:
            payload["engineering"] = _section_error(exc)

    if "online_tools" in modules:
        try:
            payload["bridge_tokens"] = summarize_bridge_tokens(user)
        except Exception as exc:
            payload["bridge_tokens"] = _section_error(exc)

    return payload
