"""Estimate the current run from recent cycle observations, with plan fallback."""
import math

from modules.aging_workspace.completion import valid_time
from modules.ot3_pmi.schedule import DURATION_SECONDS

SPEED_WINDOW_SECONDS = 30 * 60
MIN_OBSERVATION_SECONDS = 30


def count(value):
    return value if type(value) in (int, float) and math.isfinite(value) and value > 0 else None


def estimate_end(state, mode, now):
    current, target = count(state.get("current_cycle")), count(state.get("target_cycles"))
    if current and target and current <= target:
        history = state.get("history", [])[-180:]
        anchor = valid_time(history[-1].get("at"), now) if history else None
        cutoff = (anchor or now) - SPEED_WINDOW_SECONDS
        recent = []
        for point in history:
            at, cycle = valid_time(point.get("at"), now), count(point.get("cycle"))
            if at is None or at > now or cycle is None or cycle > current:
                recent = []
                break
            if at < cutoff:
                continue
            if recent and (at <= recent[-1]["at"] or cycle <= recent[-1]["cycle"]):
                recent = []
                break
            recent.append(dict(at=at, cycle=cycle))
        if len(recent) >= 2 and recent[-1]["cycle"] == current:
            first, last = recent[0], recent[-1]
            elapsed = last["at"] - first["at"]
            if elapsed >= MIN_OBSERVATION_SECONDS:
                seconds_per_cycle = elapsed / (last["cycle"] - first["cycle"])
                # The current Cycle line announces a cycle start, not its end.
                return last["at"] + (target - current + 1) * seconds_per_cycle, "observed"

    duration = DURATION_SECONDS[mode]
    started = valid_time(state.get("started_at"), now)
    if started:
        return started + duration, "fixed"
    updated = valid_time(state.get("updated_at"), now)
    if updated and current and target and current <= target:
        return updated + (target - current + 1) / target * duration, "progress"
    return None, None
