"""Dates for the next lifetime stage, expressed in Asia/Shanghai time."""
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from modules.ot3_pmi.reports import STAGES

DURATION_SECONDS = {"low_throughput": 596160, "high_throughput_1000": 486432}


def stage_schedule(stage, started_at, mode):
    if stage not in STAGES:
        raise ValueError("invalid_stage")
    if mode not in DURATION_SECONDS:
        raise ValueError("invalid_next_mode")
    try:
        start = datetime.fromisoformat(started_at.replace("Z", "+00:00"))
        if start.tzinfo is None:
            raise ValueError("timezone_required")
        start = start.astimezone(ZoneInfo("Asia/Shanghai")).replace(microsecond=0)
        end = start + timedelta(seconds=DURATION_SECONDS[mode])
    except (ValueError, OverflowError, AttributeError) as exc:
        raise ValueError("invalid_completion_time") from exc
    return dict(stage=stage, mode=mode, start=start.strftime("%Y-%m-%d %H:%M:%S"),
                end=end.strftime("%Y-%m-%d %H:%M:%S"))


def next_stage_schedule(stage, completed_at=None, next_mode=None):
    if not completed_at or not next_mode:
        return None
    if stage not in STAGES or stage == STAGES[-1]:
        raise ValueError("next_stage_unavailable")
    return stage_schedule(STAGES[STAGES.index(stage) + 1], completed_at, next_mode)
