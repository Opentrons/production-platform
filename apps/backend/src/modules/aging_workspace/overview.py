"""Read-only progress projection of the existing monitor snapshots.

No report fetching, sampling, task creation, or spreadsheet writes happen here.
"""
from __future__ import annotations

import logging
import math
import time

from modules.aging_validation.live_progress import IDENTITY_TTL, SAMPLE_TTL, live_monitor
from modules.ot3_pmi.monitor import pmi_monitor
from modules.pipette_aging.monitor import pipette_monitor

logger = logging.getLogger(__name__)


def number(value):
    return value if type(value) in (int, float) and math.isfinite(value) else None


def timestamp(value):
    value = number(value)
    return value if value is not None and value > 0 else None


def test_progress(raw, key, now, *, gripper=False, conflict=False, enabled=True):
    sampled = timestamp(raw.get("sampled_at"))
    stale = sampled is None or now - sampled > SAMPLE_TTL
    status = raw.get("status", "waiting")
    if status == "missing":
        status = "error"
    if not enabled:
        status = "disabled"
    elif conflict or status == "conflict":
        status = "conflict"
    elif stale:
        status = "offline"
    identity_at = timestamp(raw.get("identity_at")) if gripper else None
    identity_expires = identity_at + IDENTITY_TTL if identity_at else None
    if gripper and status in ("running", "waiting") and (
        not raw.get("identity_confirmed") or not raw.get("association_verified")
        or identity_expires is None or identity_expires < now
    ):
        status = "identity_unknown"

    current, target = number(raw.get("current_cycle")), number(raw.get("target_cycles"))
    if target is not None and target <= 0:
        target = None
    if current is not None and current < 0:
        current = None
    percent = min(100, current / target * 100) if current is not None and target else None
    end = source = None
    if gripper and status in ("running", "waiting", "offline"):
        anchor = timestamp(raw.get("estimate_at")) or timestamp(raw.get("updated_at"))
        remaining = number(raw.get("remaining_seconds"))
        if anchor is not None and remaining is not None and remaining >= 0:
            end = anchor + remaining
            source = raw.get("estimate_source")
    elif not gripper and status in ("running", "offline"):
        end = timestamp(raw.get("estimated_end"))
        if end:
            reported_source = raw.get("estimate_source")
            source = reported_source if reported_source in ("observed", "fixed", "progress") else "fixed" if timestamp(raw.get("started_at")) else "progress"

    return dict(
        test_key=key, session_id=raw.get("session_id"), phase=raw.get("phase"),
        mode=raw.get("mode"), status=status, current_cycle=current, target_cycles=target,
        percent=round(percent, 2) if percent is not None else None,
        previous_completed_cycles=raw.get("previous_completed_cycles", 0),
        run_current_cycle=raw.get("run_current_cycle"), run_target_cycles=raw.get("run_target_cycles"),
        sampled_at=sampled, progress_at=timestamp(raw.get("updated_at")), stale=stale,
        progress_timeout=number(raw.get("progress_timeout")) or SAMPLE_TTL,
        identity_expires_at=identity_expires,
        estimated_end=end, estimate_source=source,
        estimate_while_waiting=gripper,
        finished_at=timestamp(raw.get("finished_at")),
        completion_time_source=raw.get("completion_time_source"),
        log_path=raw.get("log_path"), error=raw.get("error"),
        progress_detail=raw.get("progress_detail"),
    )


def project_devices(kind, snapshot, now):
    devices = []
    for raw in snapshot["devices"]:
        key = f"{kind}:{raw['ip']}"
        enabled = raw.get("enabled", True)
        if kind == "gripper":
            tests = [test_progress(raw, key, now, gripper=True, enabled=enabled)]
            sn = raw.get("completed_gripper_sn") or (raw.get("gripper_sn") if raw.get("identity_confirmed") else None)
        else:
            channels = raw.get("channels", [])
            # Empty/missing logs are not additional tests on an active machine.
            selected = [c for c in channels if c.get("session_id") or
                        c.get("current_cycle") is not None or c.get("started_at") or
                        c.get("status") in ("running", "finished", "stopped", "error", "conflict")]
            tests = [test_progress(c, f"{key}:{c['mode']}", now,
                                   conflict=raw.get("association_conflict", False), enabled=enabled)
                     for c in selected]
            if not tests:
                sampled = max((timestamp(c.get("sampled_at")) or 0 for c in channels), default=0)
                idle = dict(status="offline" if any(c.get("status") == "offline" for c in channels) else "idle", sampled_at=sampled)
                tests = [test_progress(idle, key, now,
                                       conflict=raw.get("association_conflict", False), enabled=enabled)]
            sn = raw.get("sn") if kind == "pipette" else None
        devices.append(dict(
            device_key=key, device_type=kind, name=raw.get("name") or raw["ip"],
            ip=raw["ip"], sn=sn,
            detail_route="GripperDevices" if kind == "gripper" else "Ot3PmiOverview" if kind == "ot3" else None,
            tests=tests,
        ))
    return devices


def overview(*, clock=time.time, providers=None):
    now = clock()
    providers = providers if providers is not None else {
        "gripper": lambda: live_monitor().store.public(),
        "ot3": lambda: pmi_monitor().store.public(),
        "pipette": lambda: pipette_monitor().store.public(),
    }
    devices, sources = [], {}
    for kind, read in providers.items():
        try:
            snapshot = read()
            projected = project_devices(kind, snapshot, now)
            devices.extend(projected)
            sampled = [t["sampled_at"] for d in projected for t in d["tests"] if t["sampled_at"]]
            sources[kind] = dict(available=True, sampled_at=max(sampled, default=None), error=None)
        except Exception as exc:
            # A failed source must not discard the other family's progress.
            logger.exception("Could not read %s progress snapshot", kind)
            sources[kind] = dict(available=False, sampled_at=None, error=type(exc).__name__)
    devices.sort(key=lambda d: (d["device_type"], d["name"].casefold(), d["ip"]))
    return dict(server_time=now, poll_seconds=30, sample_ttl=SAMPLE_TTL,
                sources=sources, devices=devices)
