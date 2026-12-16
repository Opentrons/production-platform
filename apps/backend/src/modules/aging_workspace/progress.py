"""Progress freshness follows observed cycle duration, independently of SSH freshness."""

from modules.aging_workspace.sampling import PROGRESS_TTL


def progress_timeout(history, minimum=PROGRESS_TTL, maximum=1800):
    if len(history) > 1:
        elapsed = history[-1]["at"] - history[0]["at"]
        cycles = history[-1]["cycle"] - history[0]["cycle"]
        if elapsed > 0 and cycles > 0:
            return max(minimum, min(maximum, elapsed / cycles * 3))
    return minimum
