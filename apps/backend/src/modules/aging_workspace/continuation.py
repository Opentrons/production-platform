"""Verified continuation accounting, bound to an exact process and log file."""


def matches_continuation(record, state, sn, phase, expected):
    if not record or any(record.get(k) != state.get(k) for k in ('process_id', 'file_id')):
        return False
    if not state.get('process_id') or not state.get('file_id'):
        return False
    if record.get('sn') != sn or record.get('sn') != state.get('log_sn') or record.get('phase') != phase:
        return False
    previous, target = record.get('previous_completed_cycles'), record.get('phase_target_cycles')
    run_target = state.get('target_cycles')
    return (type(previous) is int and type(target) is int and type(run_target) is int
            and 0 < previous < target == expected and record.get('run_target_cycles') == run_target
            and previous + run_target == target)


def sampled_history(history):
    # A 3-minute log read can include many cycle-start lines. They are one
    # observation, not independent timing measurements for every cycle.
    samples = []
    for point in history:
        if samples and point['at'] == samples[-1]['at']:
            samples[-1] = point
        else:
            samples.append(point)
    return samples[-180:]
