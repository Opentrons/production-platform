"""Completion timestamps scoped to one monitor session, saved with its snapshot."""
import math


def valid_time(value, now=None):
    if type(value) not in (int, float) or not math.isfinite(value) or value <= 0:
        return None
    return value if now is None or value <= now + 300 else None


def completion_details(state, now=None):
    if not state.get("completed") or any(state.get(key) for key in ("fatal", "conflict", "identity_conflict")):
        return None, None
    finished = valid_time(state.get("finished_at"), now)
    started = valid_time(state.get("started_at"))
    source = state.get("completion_time_source")
    if finished is None or (started and finished < started) or source not in ("result", "log", "observed"):
        return None, None
    return finished, source


def record_completion(state, now, *, log_modified_at=None, newly_completed=False, initial=False):
    """Prefer an explicit result, otherwise freeze one labelled fallback time.

    A previously completed snapshot can be backfilled from the same log file's
    mtime. It must never acquire today's polling time as an alleged past finish.
    """
    if not state.get("completed"):
        state.update(finished_at=None, completion_time_source=None)
        return
    if any(state.get(key) for key in ("fatal", "conflict", "identity_conflict")):
        return
    if completion_details(state, now)[0] is not None:
        return
    modified = valid_time(log_modified_at, now)
    started = valid_time(state.get("started_at"))
    if modified and (not started or modified >= started):
        state.update(finished_at=modified, completion_time_source="log")
    elif newly_completed and not initial:
        state.update(finished_at=now, completion_time_source="observed")
