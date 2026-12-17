from types import SimpleNamespace

import pytest

from modules.aging_validation.live_progress import LiveMonitor, LiveStore, empty_run
from modules.aging_workspace.sampling import LOG_SAMPLE_INTERVAL, SAMPLE_TTL, LEASE_SECONDS
from modules.ot3_pmi.monitor import PmiMonitor, PmiStore
from modules.pipette_aging.monitor import PipetteStore


@pytest.mark.parametrize('monitor_type', [LiveMonitor, PmiMonitor])
def test_workers_wait_three_minutes_without_losing_their_lease(tmp_path, monkeypatch, monitor_type):
    from modules.aging_workspace import store as workspace
    monkeypatch.setattr(workspace, 'workspace_store', lambda: SimpleNamespace(observe=lambda *_: None))
    clock = [1000]
    store = LiveStore(tmp_path/'monitor.sqlite3', clock=lambda: clock[0])
    store.configure('192.168.6.66', 'Station')
    other = LiveStore(store.path, clock=lambda: clock[0])
    samples, waits = [], []

    class Reader:
        def __init__(self, ip): pass
        def sample(self, state, now):
            samples.append(now)
            return {**state, 'sampled_at': now, 'current_cycle': len(samples),
                    'target_cycles': 19500, 'session_id': 'run', 'process_running': True}
        def identity(self): return 'GRP123'
        def close(self): pass

    class Event:
        def is_set(self): return len(waits) >= 2
        def wait(self, seconds):
            waits.append(seconds)
            clock[0] += seconds
            assert not other.claim('192.168.6.66', 'other-worker'), 'Lease must span the wait'

    monitor = monitor_type(store, reader_factory=Reader)
    monitor.stop_event = Event()
    monitor._collect('192.168.6.66')
    assert samples == [1000, 1180]
    assert waits == [180, 180]
    assert LEASE_SECONDS > LOG_SAMPLE_INTERVAL


@pytest.mark.parametrize('kind', ['gripper', 'ot3', 'pipette'])
def test_snapshot_stays_fresh_between_three_minute_samples(tmp_path, kind):
    clock = [1000]
    cls = {'gripper': LiveStore, 'ot3': PmiStore, 'pipette': PipetteStore}[kind]
    store = cls(tmp_path/'snapshot.sqlite3', clock=lambda: clock[0])
    store.configure('192.168.6.66', 'Station')
    store.claim('192.168.6.66', 'test')
    state = {**empty_run('run', 'file'), 'sampled_at': 1000, 'identity_at': 1000,
             'identity_source': 'instruments', 'gripper_sn': 'GRP123',
             'process_running': True, 'process_id': 'pid', 'current_cycle': 10, 'target_cycles': 19500,
             'progress_at': 1000, 'cycle_observed_at': 1000, 'updated_at': 1000}
    if kind == 'ot3':
        state = dict(sampled_at=1000, channels={'low_throughput': state})
    store.save('192.168.6.66', 'test', state)

    def status():
        device = store.public()['devices'][0]
        return device['status'] if kind == 'gripper' else device['channels'][0]['status']

    for age in (0, 180, 360, SAMPLE_TTL):
        clock[0] = 1000 + age
        assert status() == 'running'
    clock[0] += 1
    assert status() == 'offline'
