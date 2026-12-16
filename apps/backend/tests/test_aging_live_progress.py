import base64
import json

import pytest

from modules.aging_validation.live_progress import (
    LiveStore, PROBE_SCRIPT, RemoteReader, empty_run, gripper_serial, parse_lines, use_log_identity,
    SAMPLE_TTL, IDENTITY_TTL, PROGRESS_TTL,
)


def test_cycle_parsing_chunk_boundaries_and_start_not_completion():
    state = empty_run('session', 'file')
    parse_lines(state, b'-> Starting Test Cycle 871', 100)
    assert state['current_cycle'] is None
    parse_lines(state, b'3/39000\n', 102)
    assert state['current_cycle'] == 8713
    assert state['target_cycles'] == 39000
    assert not state['completed']
    assert state['history'] == [{'at': 102, 'cycle': 8713}]
    parse_lines(state, b'-> Starting Test Cycle 39000/39000\n', 104)
    assert not state['completed']
    parse_lines(state, b'Lifetime Test Completed!\n', 105)
    assert state['completed']


def test_generated_script_metadata_and_failure_result_are_recognized():
    state = empty_run('session', 'file')
    parse_lines(state, b'Gripper SN: GRP123\nLifetime Progress: 1/2 Lifetime\n-> Starting Test Cycle 1/39000\n', 100)
    assert state['log_sn'] == 'GRP123' and state['phase'] == '1/2 Lifetime'
    parse_lines(state, b'Lifetime Test Failed (exit=2)\n', 101)
    assert state['fatal'] and not state['completed']


def test_old_tail_is_not_recent_progress_and_restart_clears_phase():
    state = empty_run('old', 'file')
    parse_lines(state, b'gripper_lifetime_test_run-test_SN-GRP123_progress-1_2_life.csv\n-> Starting Test Cycle 50/39000\n', 100, initial=True)
    assert state['phase'] == '1/2 Lifetime'
    assert state['log_sn'] == 'GRP123'
    assert state['progress_at'] is None
    parse_lines(state, b'-> Starting Test Cycle 1/39000\n', 200)
    assert state['session_id'] != 'old'
    assert state['phase'] is None and state['log_sn'] is None
    assert state['history'] == [{'at': 200, 'cycle': 1}]
    parse_lines(state, b'-> Starting Test Cycle 50000/39000\n', 201)
    assert state['current_cycle'] == 1


def test_identity_uses_real_serial_not_api_id():
    assert gripper_serial({'data': [{'instrumentType': 'gripper', 'serialNumber': 'GRP123'}]}) == 'GRP123'
    assert gripper_serial({'data': [{'instrumentType': 'gripper', 'id': 'object-id'}]}) is None
    assert gripper_serial({'data': [{'instrumentType': 'pipette', 'serialNumber': 'P123'}]}) is None
    with pytest.raises(ValueError):
        gripper_serial({'data': [{'instrumentType': 'gripper', 'serial': 'A'}, {'instrumentType': 'gripper', 'serial': 'B'}]})


@pytest.mark.parametrize('line', [
    'Gripper SN: GRPV1220240529004',
    'Gripper Serial Number = GRPV1220240529004',
    '"gripper_serial_number": "GRPV1220240529004"',
    'gripper_lifetime_test_run-26-11-25-01-19-51_force_20_SN-GRPV1220240529004_progress-1_4_life.csv',
])
def test_supported_log_sn_forms_are_bound_to_current_process(line):
    state = {**empty_run('run', 'file'), 'process_id': 'process'}
    parse_lines(state, (line + '\n').encode(), 100, initial=True)
    assert use_log_identity(state, 101)
    assert state['gripper_sn'] == 'GRPV1220240529004'
    assert state['identity_source'] == 'log'
    assert state['identity_at'] == 101


def test_log_identity_does_not_guess_or_use_conflicting_or_unverified_metadata():
    state = empty_run('run', 'file')
    parse_lines(state, b'Gripper SN: unknown\n-> Starting Test Cycle 8713/39000\n', 100)
    assert not use_log_identity(state, 101)
    state['log_sn'] = 'GRP123'
    assert not use_log_identity(state, 101), 'An old file without a verified test process is not a mounted identity'
    state.update(process_id='process', conflict='log_not_current')
    assert not use_log_identity(state, 101)
    state.update(conflict=None, http_gripper_sn='OTHER', http_identity_at=100)
    assert not use_log_identity(state, 101)
    assert state['identity_conflict'] == 'log_sn_mismatch'
    state.update(http_gripper_sn=None, identity_conflict=None)
    parse_lines(state, b'Gripper SN: OTHER\n', 102)
    assert state['identity_conflict'] == 'log_sn_changed'
    assert not use_log_identity(state, 102)


def configured(tmp_path):
    clock = [1000.0]
    store = LiveStore(tmp_path / 'live.sqlite3', clock=lambda: clock[0])
    store.configure('192.168.6.66', 'Aging station 01')
    assert store.claim('192.168.6.66', 'worker')
    state = {**empty_run('run', 'file'), 'gripper_sn': 'GRP123', 'identity_at': 1000,
             'sampled_at': 1000, 'process_running': True, 'process_id': 'pid', 'progress_at': 1000,
             'current_cycle': 8713, 'target_cycles': 39000}
    store.save('192.168.6.66', 'worker', state)
    return store, state, clock


def test_named_device_status_binding_and_restart_guard(tmp_path):
    store, state, clock = configured(tmp_path)
    result = store.public()['devices'][0]
    assert result['name'] == 'Aging station 01'
    assert result['status'] == 'running'
    assert result['percent'] == 22.34
    assert result['linked_gripper_sn'] == 'GRP123'
    assert result['phase'] is None, '39000 alone must not infer a lifetime stage'
    store.bind('192.168.6.66', 'run', 'GRP123', '1/2 Lifetime')
    assert store.public()['devices'][0]['phase'] == '1/2 Lifetime'
    with pytest.raises(ValueError, match='stage_target_mismatch'):
        store.bind('192.168.6.66', 'run', 'GRP123', '1/4 Lifetime')
    state['session_id'] = 'new-run'
    store.save('192.168.6.66', 'worker', state)
    assert store.public()['devices'][0]['phase'] is None
    with pytest.raises(ValueError, match='session_changed'):
        store.bind('192.168.6.66', 'run', 'GRP123', '1/2 Lifetime')
    clock[0] += SAMPLE_TTL + 1
    assert store.public()['devices'][0]['status'] == 'offline'


def test_stage_binding_uses_logged_starting_stage(tmp_path):
    store, state, _ = configured(tmp_path)
    parse_lines(state, b'Lifetime Progress: 1/4 Lifetime\nLifetime Starting Stage: 0\n', 1000)
    store.save('192.168.6.66', 'worker', state)
    store.bind('192.168.6.66', 'run', 'GRP123', '1/4 Lifetime')
    device = store.public()['devices'][0]
    assert device['phase'] == '1/4 Lifetime'
    assert device['conflict'] is None
    assert device['target_cycles'] == 39000


def test_ot3_display_name_replaces_legacy_hostname_but_preserves_custom_name(tmp_path):
    store, state, clock = configured(tmp_path)
    state.update(hostname='45a0bf', machine_name='GLifetime1')
    store.save('192.168.6.66', 'worker', state)
    store.configure('192.168.6.66', '45a0bf')
    assert store.public()['devices'][0]['name'] == '45a0bf', 'An explicit machine name must be respected'
    with store.connect() as db:
        db.execute("UPDATE aging_live_devices SET name_explicit=0 WHERE ip='192.168.6.66'")
    assert store.public()['devices'][0]['name'] == 'GLifetime1'
    store.configure('192.168.6.66', '')
    assert store.public()['devices'][0]['name'] == 'GLifetime1'
    store.configure('192.168.6.66', 'Aging station 01')
    assert store.public()['devices'][0]['name'] == 'Aging station 01'


def test_manual_sn_works_without_api_or_log_and_can_bind_a_stage(tmp_path):
    store, state, clock = configured(tmp_path)
    state.update(gripper_sn=None, identity_at=None, identity_error='instruments_http_502')
    store.save('192.168.6.66', 'worker', state)
    store.configure('192.168.6.66', 'Manual machine name', gripper_sn='GRPV1220240529004', session_id='run')
    device = store.public()['devices'][0]
    assert device['name'] == 'Manual machine name'
    assert device['gripper_sn'] == 'GRPV1220240529004'
    assert device['identity_source'] == 'manual' and device['identity_confirmed']
    assert device['association_verified'] and device['status'] == 'running'
    assert device['error'] is None
    store.bind('192.168.6.66', 'run', 'GRPV1220240529004', '1/2 Lifetime')
    assert store.public()['devices'][0]['phase'] == '1/2 Lifetime'
    # A normal sampler write must not overwrite a user configuration.
    store.save('192.168.6.66', 'worker', state)
    assert store.public()['devices'][0]['gripper_sn'] == 'GRPV1220240529004'
    # Pause/name-only requests omit the manual field and preserve it.
    store.configure('192.168.6.66', 'Renamed', False)
    assert store.public()['devices'][0]['configured_gripper_sn'] == 'GRPV1220240529004'
    restored = LiveStore(store.path, clock=lambda: clock[0])
    assert restored.public()['devices'][0]['name'] == 'Renamed'


def test_manual_sn_conflict_clear_and_run_change_are_handled(tmp_path):
    store, state, clock = configured(tmp_path)
    store.configure('192.168.6.66', 'Machine', gripper_sn='OTHER-SN', session_id='run')
    device = store.public()['devices'][0]
    assert device['status'] == 'conflict' and device['conflict'] == 'manual_sn_mismatch'
    assert not device['association_verified']
    with pytest.raises(ValueError, match='identity_conflict'):
        store.bind('192.168.6.66', 'run', 'OTHER-SN', '1/2 Lifetime')
    store.configure('192.168.6.66', 'Machine', gripper_sn='', session_id='run')
    assert store.public()['devices'][0]['gripper_sn'] == 'GRP123'
    store.configure('192.168.6.66', 'Machine', gripper_sn='GRP123', session_id='run')
    state.update(session_id='new-run', gripper_sn=None, identity_at=None)
    store.save('192.168.6.66', 'worker', state)
    device = store.public()['devices'][0]
    assert device['manual_sn_pending'] and not device['identity_confirmed']
    with pytest.raises(ValueError, match='session_changed'):
        store.configure('192.168.6.66', 'Machine', gripper_sn='GRP123', session_id='run')
    store.configure('192.168.6.66', 'Machine', gripper_sn='GRP123', session_id='new-run')
    assert store.public()['devices'][0]['manual_sn_active']


def test_manual_sn_before_first_sample_and_invalid_values(tmp_path):
    store = LiveStore(tmp_path / 'live.sqlite3', clock=lambda: 1000)
    store.configure('192.168.6.66', 'Machine', gripper_sn='GRP123')
    assert store.public()['devices'][0]['manual_sn_pending']
    assert store.claim('192.168.6.66', 'worker')
    state = {**empty_run('first-run', 'file'), 'sampled_at': 1000, 'process_id': 'pid'}
    store.save('192.168.6.66', 'worker', state)
    assert store.public()['devices'][0]['manual_sn_active']
    for value in ['bad sn', 'unknown', 'SN;rm', 'A' * 129]:
        with pytest.raises(ValueError, match='invalid_gripper_sn'):
            store.configure('192.168.6.66', '', gripper_sn=value)


def test_saving_name_in_auto_mode_preserves_stage_binding(tmp_path):
    store, state, clock = configured(tmp_path)
    store.bind('192.168.6.66', 'run', 'GRP123', '1/2 Lifetime')
    store.configure('192.168.6.66', 'New machine name', gripper_sn='', session_id='run')
    assert store.public()['devices'][0]['phase'] == '1/2 Lifetime'


def test_existing_monitor_database_migrates_without_losing_snapshots(tmp_path):
    import sqlite3
    path = tmp_path / 'old-live.sqlite3'
    with sqlite3.connect(path) as db:
        db.execute('''CREATE TABLE aging_live_devices (
            ip TEXT PRIMARY KEY,name TEXT NOT NULL,enabled INTEGER NOT NULL DEFAULT 1,
            snapshot TEXT NOT NULL DEFAULT '{}',owner TEXT NOT NULL DEFAULT '',lease REAL NOT NULL DEFAULT 0,
            binding_run TEXT,binding_sn TEXT,binding_stage TEXT)''')
        db.execute('INSERT INTO aging_live_devices(ip,name,snapshot) VALUES (?,?,?)', ('192.168.6.66', 'Original name', '{"session_id":"old-run"}'))
    store = LiveStore(path)
    assert store.rows()[0]['manual_sn'] == ''
    assert store.rows()[0]['name'] == 'Original name'
    assert json.loads(store.rows()[0]['snapshot'])['session_id'] == 'old-run'
    assert LiveStore(path).rows()[0]['name'] == 'Original name'


def test_conflicts_failure_and_expired_identity(tmp_path):
    store, state, clock = configured(tmp_path)
    state['log_sn'] = 'OTHER'
    store.save('192.168.6.66', 'worker', state)
    assert store.public()['devices'][0]['conflict'] == 'log_sn_mismatch'
    assert not store.public()['devices'][0]['association_verified']
    state.update(log_sn=None, identity_at=1000 - IDENTITY_TTL - 1)
    store.save('192.168.6.66', 'worker', state)
    assert store.public()['devices'][0]['status'] == 'identity_unknown'
    state.update(identity_at=1000, fatal=True)
    store.save('192.168.6.66', 'worker', state)
    assert store.public()['devices'][0]['status'] == 'error'


def test_shared_worker_lease_and_duplicate_mounted_sn(tmp_path):
    store, state, clock = configured(tmp_path)
    other = LiveStore(store.path, clock=lambda: clock[0])
    assert not other.claim('192.168.6.66', 'other-worker')
    assert not other.save('192.168.6.66', 'other-worker', {})
    store.configure('192.168.6.67', '')
    assert store.claim('192.168.6.67', 'worker')
    store.save('192.168.6.67', 'worker', state)
    assert all(d['status'] == 'conflict' for d in store.public()['devices'])
    store.configure('192.168.6.67', '', False)
    assert store.public()['devices'][0]['status'] == 'running'
    store.remove('192.168.6.66')
    assert not store.save('192.168.6.66', 'worker', state)


def test_process_exit_is_not_completion_and_eta_uses_cycle_start(tmp_path):
    store, state, clock = configured(tmp_path)
    state.update(current_cycle=39000)
    store.save('192.168.6.66', 'worker', state)
    result = store.public()['devices'][0]
    assert result['status'] == 'running'
    assert result['remaining_seconds'] > 0
    state.update(process_running=False)
    store.save('192.168.6.66', 'worker', state)
    stopped = store.public()['devices'][0]
    assert stopped['status'] == 'stopped'
    assert stopped['remaining_seconds'] is None


def test_eta_survives_a_gap_between_log_updates(tmp_path):
    store, state, clock = configured(tmp_path)
    running = store.public()['devices'][0]
    assert running['estimate_at'] == 1000
    clock[0] += SAMPLE_TTL + 1
    state['sampled_at'] = clock[0]
    state['identity_at'] = clock[0]
    store.save('192.168.6.66', 'worker', state)

    waiting = store.public()['devices'][0]
    assert waiting['status'] == 'waiting'
    assert waiting['remaining_seconds'] == running['remaining_seconds']
    assert waiting['estimate_at'] == running['estimate_at']

    clock[0] += SAMPLE_TTL + 1
    offline = store.public()['devices'][0]
    assert offline['status'] == 'offline'
    assert offline['remaining_seconds'] == running['remaining_seconds']
    assert offline['estimate_at'] == running['estimate_at']


@pytest.mark.parametrize('invalid', ['completed', 'fatal', 'conflict'])
def test_offline_estimate_does_not_extrapolate_ended_or_conflicting_runs(tmp_path, invalid):
    store, state, clock = configured(tmp_path)
    state[invalid] = False if invalid == 'process_running' else 'log_not_current' if invalid == 'conflict' else True
    store.save('192.168.6.66', 'worker', state)
    clock[0] += 1000
    result = store.public()['devices'][0]
    assert result['remaining_seconds'] is None


@pytest.mark.parametrize('process_running', [True, False])
def test_offline_gripper_reconnect_identity_reset_still_uses_saved_log_speed(tmp_path, process_running):
    store, state, clock = configured(tmp_path)
    state.update(identity_at=None, log_sn='GRP123', process_running=process_running,
                 connection_error='OpentronsSshError',
                 history=[dict(at=900, cycle=8711), dict(at=1000, cycle=8713)])
    store.save('192.168.6.66', 'worker', state)
    clock[0] += 86400
    result = store.public()['devices'][0]
    assert result['status'] == 'offline' and not result['identity_confirmed']
    assert not result['association_verified']
    assert result['estimate_source'] == 'observed' and result['estimate_at'] == 1000
    assert result['remaining_seconds'] == (39000-8713+1)*50
    clock[0] += 3600
    assert store.public()['devices'][0]['remaining_seconds'] == result['remaining_seconds']


def test_initial_cycles_provide_an_eta_before_new_log_updates(tmp_path):
    store, state, _ = configured(tmp_path)
    state.update(current_cycle=None, target_cycles=None, progress_at=None)
    parse_lines(state, b'-> Starting Test Cycle 8713/39000\n', 1000, initial=True)
    store.save('192.168.6.66', 'worker', state)

    waiting = store.public()['devices'][0]
    assert waiting['status'] == 'waiting'
    assert waiting['updated_at'] is None
    assert waiting['estimate_at'] == 1000
    assert waiting['estimate_source'] == 'baseline'
    assert waiting['remaining_seconds'] == pytest.approx((39000 - 8713 + 1) / 19500 * 4.09 * 86400)


def test_read_only_probe_compiles_and_config_rejects_invalid_hosts(tmp_path):
    compile(PROBE_SCRIPT, '<remote-probe>', 'exec')
    store = LiveStore(tmp_path / 'live.sqlite3')
    for host in ['localhost', '127.0.0.1', '0.0.0.0', '224.0.0.1', '192.168.6.66; reboot']:
        with pytest.raises(ValueError): store.configure(host, '')


class FakeRemote:
    """SFTP and process probe fixture; never opens an OT3 connection."""
    def __init__(self):
        self.content = b'-> Starting Test Cycle 8713/39000\n'
        self.process = {'id': 'boot:12:100', 'target': 39000, 'stdout_id': '1:2'}
        self.file_id = '1:2'
        self.mtime = None
        self.read_sizes = []

    def exec_command(self, command, **kwargs):
        import io
        from types import SimpleNamespace
        payload = {'hostname': 'OT3-66', 'file_id': self.file_id, 'processes': [self.process] if self.process else []}
        stream = io.BytesIO(json.dumps(payload).encode())
        stream.channel = SimpleNamespace(recv_exit_status=lambda: 0)
        return None, stream, io.BytesIO()

    def open(self, path, mode):
        import io
        from types import SimpleNamespace
        outer = self
        class File(io.BytesIO):
            def stat(self): return SimpleNamespace(st_size=len(outer.content), st_mtime=outer.mtime)
            def read(self, size=-1):
                data = super().read(size)
                outer.read_sizes.append(len(data))
                return data
        return File(self.content)


def reader_fixture():
    remote = FakeRemote()
    reader = RemoteReader('192.168.6.66')
    reader.client = reader.sftp = remote
    reader.connect = lambda: None
    return reader, remote


def test_incremental_tail_partial_lines_restart_and_rotation():
    reader, remote = reader_fixture()
    state = reader.sample({}, 100)
    original_run = state['session_id']
    assert state['current_cycle'] == 8713
    assert state['progress_at'] is None
    remote.content += b'-> Starting Test Cycle 871'
    state = reader.sample(state, 102)
    assert state['current_cycle'] == 8713
    remote.content += b'4/39000\n'
    state = reader.sample(state, 104)
    assert state['current_cycle'] == 8714 and state['progress_at'] == 104
    assert state['session_id'] == original_run
    # A new PID/run reuses the same log inode and starts from a lower cycle.
    remote.process['id'] = 'boot:99:500'
    remote.content = b'-> Starting Test Cycle 1/39000\n'
    state = reader.sample(state, 106)
    assert state['session_id'] != original_run and state['current_cycle'] == 1
    second_run = state['session_id']
    remote.file_id = remote.process['stdout_id'] = '1:3'
    remote.content = b'-> Starting Test Cycle 2/39000\n'
    state = reader.sample(state, 108)
    assert state['session_id'] != second_run and state['current_cycle'] == 2


def test_overwritten_log_that_grows_past_old_offset_is_detected():
    reader, remote = reader_fixture()
    state = reader.sample({}, 100)
    previous = state['session_id']
    state['phase'] = '1/2 Lifetime'
    state['gripper_sn'], state['identity_at'] = 'OLD', 100
    remote.content = b'New startup\n' + b'-> Starting Test Cycle 1/39000\n' * 5
    state = reader.sample(state, 102)
    assert state['session_id'] != previous
    assert state['phase'] is None and state['gripper_sn'] is None
    assert state['current_cycle'] == 1
    assert state['progress_at'] is None


def test_long_log_reads_startup_sn_once_without_polling_the_whole_file():
    from modules.aging_validation.live_progress import MAX_READ
    reader, remote = reader_fixture()
    remote.content = b'Gripper SN: GRP123\n' + b'ordinary output\n' * 25000 + b'-> Starting Test Cycle 8713/39000\n'
    state = reader.sample({}, 100)
    assert state['log_sn'] == 'GRP123'
    assert use_log_identity(state, 100)
    assert sum(remote.read_sizes) <= 2 * MAX_READ + 128
    remote.read_sizes.clear()
    state = reader.sample(state, 130)
    assert sum(remote.read_sizes) <= 128, 'Unchanged logs must not rescan the startup header'
    remote.content = b'-> Starting Test Cycle 1/39000\n'
    state = reader.sample(state, 160)
    assert state['gripper_sn'] is None and state['log_sn'] is None
    assert not use_log_identity(state, 160)


def test_log_identity_survives_stopped_robot_server_and_allows_stage_binding(tmp_path):
    from modules.aging_validation.live_progress import LiveMonitor
    from modules.robots.api_client.client import OpentronsApiError
    store, state, clock = configured(tmp_path)
    class Reader:
        def __init__(self, ip): pass
        def close(self): pass
        def sample(self, value, now):
            value.update(log_sn='GRP123', sampled_at=now)
            return value
        def identity(self):
            monitor.stop_event.set()
            raise OpentronsApiError('stopped', status_code=502)
    monitor = LiveMonitor(store, reader_factory=Reader)
    store.release('192.168.6.66', 'worker')
    assert store.claim('192.168.6.66', monitor.owner)
    monitor._collect('192.168.6.66')
    device = store.public()['devices'][0]
    assert device['gripper_sn'] == 'GRP123'
    assert device['identity_source'] == 'log' and device['identity_confirmed']
    assert device['association_verified'] and device['status'] == 'running'
    assert device['error'] is None
    store.bind('192.168.6.66', 'run', 'GRP123', '1/2 Lifetime')


def test_probe_rejects_wrong_output_and_target_mismatch():
    reader, remote = reader_fixture()
    remote.process['stdout_id'] = 'other-file'
    assert reader.sample({}, 100)['conflict'] == 'log_not_current'
    remote.process['stdout_id'] = remote.file_id
    remote.process['target'] = 19500
    assert reader.sample({}, 102)['conflict'] == 'process_target_mismatch'


def test_completed_gripper_log_backfills_once_and_survives_restart(tmp_path):
    reader, remote = reader_fixture()
    remote.process = None
    remote.mtime = 900
    remote.content = b'Gripper SN: GRP123\n-> Starting Test Cycle 39000/39000\nLifetime Test Completed!\n'
    state = reader.sample({}, 1000)
    assert state['finished_at'] == 900 and state['completion_time_source'] == 'log'
    remote.mtime = 1010
    state = reader.sample(state, 1030)
    assert state['finished_at'] == 900, 'Later file writes must not move completion'
    store = LiveStore(tmp_path / 'finish.sqlite3', clock=lambda: 1030)
    store.configure('192.168.6.66', 'Station')
    store.claim('192.168.6.66', 'test')
    state.update(gripper_sn='GRP123', identity_at=1030, sampled_at=1030)
    store.save('192.168.6.66', 'test', state)
    assert LiveStore(store.path, clock=lambda: 1030).public()['devices'][0]['finished_at'] == 900
    remote.process = dict(id='boot:next:run', stdout_id=remote.file_id, target=39000)
    remote.content = b'-> Starting Test Cycle 1/39000\n'
    state = reader.sample(state, 1060)
    assert state['finished_at'] is None and not state['completed']


def test_gripper_live_completion_observation_is_not_used_for_historical_logs():
    reader, remote = reader_fixture()
    state = reader.sample({}, 1000)
    remote.content += b'Lifetime Test Completed!\n'
    state = reader.sample(state, 1030)
    assert state['finished_at'] == 1030 and state['completion_time_source'] == 'observed'
    assert reader.sample(state, 1060)['finished_at'] == 1030
    historical = reader.sample({}, 2000)
    assert historical['completed'] and historical['finished_at'] is None


def test_gripper_completion_time_is_not_associated_with_a_conflicting_sn(tmp_path):
    store, state, _ = configured(tmp_path)
    state.update(completed=True, finished_at=990, completion_time_source='result')
    store.save('192.168.6.66', 'worker', state)
    assert store.public()['devices'][0]['finished_at'] == 990
    store.configure('192.168.6.66', 'Machine', gripper_sn='OTHER-SN', session_id='run')
    result = store.public()['devices'][0]
    assert result['status'] == 'conflict' and result['finished_at'] is None


def test_gripper_result_time_is_bound_to_task_sn_and_phase_and_handles_long_logs():
    reader, remote = reader_fixture()
    header = b'Automation Task: task\nGripper SN: GRP123\nLifetime Progress: 1/2 Lifetime\n'
    result = dict(schema_version=1, test_type='gripper', task_id='task', sn='GRP123',
                  phase='1/2 Lifetime', state='finished', exit_code=0, finished_at=990)
    for change in [dict(task_id='other'), dict(sn='OTHER'), dict(phase='1/4 Lifetime'),
                   dict(exit_code=1), dict(finished_at=2000), dict(finished_at=True)]:
        state = parse_lines(empty_run('run', 'file'), header, 1000)
        parse_lines(state, ('Gripper Result: ' + json.dumps({**result, **change}) + '\n').encode(), 1000)
        assert not state['completed'] and state['finished_at'] is None
    remote.mtime = 999
    remote.content = header + b'ordinary output\n' * 25000 + b'-> Starting Test Cycle 39000/39000\n'
    remote.content += ('Gripper Result: ' + json.dumps(result) + '\nLifetime Test Completed!\n').encode()
    state = reader.sample({}, 1000)
    assert state['finished_at'] == 990 and state['completion_time_source'] == 'result'
    parse_lines(state, b'-> Starting Test Cycle 1/39000\n', 1030)
    assert state['finished_at'] is None


def test_monitor_reconnect_reuses_persisted_session_and_revalidates_identity(tmp_path):
    from modules.aging_validation.live_progress import LiveMonitor
    store, state, clock = configured(tmp_path)
    observations = []
    class Reader:
        def __init__(self, ip): pass
        def close(self): pass
        def sample(self, value, now):
            observations.append((value.get('session_id'), value.get('identity_at')))
            value.update(sampled_at=now)
            return value
        def identity(self):
            monitor.stop_event.set()
            return 'GRP123'
    monitor = LiveMonitor(store, reader_factory=Reader)
    store.release('192.168.6.66', 'worker')
    assert store.claim('192.168.6.66', monitor.owner)
    monitor._collect('192.168.6.66')
    assert observations == [('run', None)]
    assert store.public()['devices'][0]['identity_confirmed']


@pytest.mark.parametrize('mounted_sn', [None, 'OTHER-SN'])
def test_completed_run_survives_removal_or_replacement_without_claiming_current_mount(tmp_path, mounted_sn, monkeypatch):
    from modules.aging_validation.live_progress import LiveMonitor
    from modules.aging_workspace.store import WorkspaceStore
    archive = WorkspaceStore(tmp_path / 'aging_workspace.sqlite3')
    monkeypatch.setattr('modules.aging_workspace.store.workspace_store', lambda: archive)
    store, state, clock = configured(tmp_path)
    store.bind('192.168.6.66', 'run', 'GRP123', '1/2 Lifetime')
    store.configure('192.168.6.66', 'Machine', gripper_sn='GRP123', session_id='run')
    state.update(completed=True, process_running=False, finished_at=990, completion_time_source='result')
    store.save('192.168.6.66', 'worker', state)
    class Reader:
        def __init__(self, ip): pass
        def close(self): pass
        def sample(self, value, now):
            value.update(sampled_at=now)
            return value
        def identity(self):
            monitor.stop_event.set()
            return mounted_sn
    monitor = LiveMonitor(store, reader_factory=Reader)
    store.release('192.168.6.66', 'worker')
    store.claim('192.168.6.66', monitor.owner)
    monitor._collect('192.168.6.66')
    result = store.public()['devices'][0]
    assert result['status'] == 'finished' and result['conflict'] is None
    assert result['session_id'] == 'run' and result['phase'] == '1/2 Lifetime'
    assert result['completed_gripper_sn'] == 'GRP123' and result['finished_at'] == 990
    assert not result['identity_confirmed'] and not result['association_verified']
    restored = LiveStore(store.path, clock=lambda: clock[0]).public()['devices'][0]
    assert restored['completed_gripper_sn'] == 'GRP123' and restored['finished_at'] == 990
    saved = json.loads(store.rows()[0]['snapshot'])
    parse_lines(saved, b'-> Starting Test Cycle 1/39000\n', 1030)
    assert saved['completed_run'] is None and not saved['completed']


def test_legacy_false_removal_conflict_recovers_only_matching_completed_archive(tmp_path):
    from modules.aging_workspace.store import WorkspaceStore
    store, state, clock = configured(tmp_path)
    store.bind('192.168.6.66', 'run', 'GRP123', '1/2 Lifetime')
    store.configure('192.168.6.66', 'Machine', gripper_sn='GRP123', session_id='run')
    state.update(completed=True, process_running=False, finished_at=990, completion_time_source='result')
    store.save('192.168.6.66', 'worker', state)
    archive = WorkspaceStore(tmp_path / 'aging_workspace.sqlite3', clock=lambda: clock[0])
    archive.observe('gripper', store.public()['devices'])
    state.update(session_id='false-restart', identity_conflict='mounted_sn_changed',
                 gripper_sn=None, http_gripper_sn=None, identity_at=None, phase=None)
    for delta in [dict(finished_at=991), dict(target_cycles=19500), dict(http_gripper_sn='OTHER'), dict(process_running=True)]:
        altered = {**state, **delta}
        store.preserve_completed_run(store.rows()[0], altered, clock[0])
        assert altered['identity_conflict'] == 'mounted_sn_changed'
    store.preserve_completed_run(store.rows()[0], state, clock[0])
    assert state['session_id'] == 'run' and state['identity_conflict'] is None
    store.save('192.168.6.66', 'worker', state)
    result = store.public()['devices'][0]
    assert result['status'] == 'finished' and result['phase'] == '1/2 Lifetime'
    assert result['completed_gripper_sn'] == 'GRP123' and result['finished_at'] == 990


def test_missing_sn_during_running_test_does_not_invent_a_device_change(tmp_path, monkeypatch):
    from modules.aging_validation.live_progress import LiveMonitor
    from modules.aging_workspace.store import WorkspaceStore
    archive = WorkspaceStore(tmp_path / 'aging_workspace.sqlite3')
    monkeypatch.setattr('modules.aging_workspace.store.workspace_store', lambda: archive)
    store, _, _ = configured(tmp_path)
    class Reader:
        def __init__(self, ip): pass
        def close(self): pass
        def sample(self, value, now): return value
        def identity(self):
            monitor.stop_event.set()
            return None
    monitor = LiveMonitor(store, reader_factory=Reader)
    store.release('192.168.6.66', 'worker')
    store.claim('192.168.6.66', monitor.owner)
    monitor._collect('192.168.6.66')
    result = store.public()['devices'][0]
    assert result['status'] == 'identity_unknown' and result['conflict'] is None


def test_identity_bypasses_environment_proxy_and_ssh_fallback_is_read_only(monkeypatch):
    import io
    from types import SimpleNamespace
    from modules.aging_validation import live_progress as live
    observations = []
    class Session:
        trust_env = True
        def __enter__(self): return self
        def __exit__(self, *args): pass
        def get(self, url, **kwargs):
            observations.append((url, self.trust_env))
            return SimpleNamespace(status_code=502)
    monkeypatch.setattr(live.requests, 'Session', Session)
    reader = RemoteReader('192.168.6.66')
    reader.connect = lambda: None
    commands = []
    def exec_command(command, **kwargs):
        commands.append(command)
        return None, io.BytesIO(json.dumps({'status': 200, 'payload': {'data': [{'instrumentType': 'gripper', 'serialNumber': 'REAL-SN'}]}}).encode()), None
    reader.client = SimpleNamespace(exec_command=exec_command)
    assert reader.identity() == 'REAL-SN'
    assert observations == [('http://192.168.6.66:31950/instruments', False)]
    assert len(commands) == 1 and '127.0.0.1:31950/instruments' in commands[0]
    assert 'hardware_testing' not in commands[0]
    compile(live.LOCAL_INSTRUMENTS_SCRIPT, '<local-instruments>', 'exec')


def test_monitor_routes_separate_from_manual_upload(tmp_path, monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from types import SimpleNamespace
    from api.routers import aging_ot3
    store, state, clock = configured(tmp_path)
    monitor = SimpleNamespace(store=store, start=lambda: None)
    monkeypatch.setattr(aging_ot3, 'live_monitor', lambda: monitor)
    app = FastAPI()
    app.include_router(aging_ot3.router)
    with TestClient(app) as client:
        base = '/production/aging-validation/ot3/monitor'
        assert client.get(base).json()['devices'][0]['name'] == 'Aging station 01'
        assert client.put(base + '/devices', json={'ip': '192.168.6.68', 'name': 'Machine 03'}).status_code == 200
        assert client.put(base + '/devices', json={'ip': 'bad-host'}).status_code in (400, 422)
        saved = client.put(base + '/devices', json={'ip': '192.168.6.66', 'name': 'User machine name', 'gripper_sn': 'GRP123', 'session_id': 'run'})
        assert saved.status_code == 200
        device = next(d for d in saved.json()['devices'] if d['ip'] == '192.168.6.66')
        assert device['name'] == 'User machine name' and device['identity_source'] == 'manual'
        assert client.put(base + '/devices', json={'ip': '192.168.6.66', 'gripper_sn': 'bad sn', 'session_id': 'run'}).status_code == 400
        assert client.post(base + '/devices/192.168.6.66/stage', json={'session_id': 'run', 'gripper_sn': 'GRP123', 'phase': '1/2 Lifetime'}).status_code == 200
        assert client.post(base + '/devices/192.168.6.66/stage', json={'session_id': 'old', 'gripper_sn': 'GRP123', 'phase': '1/2 Lifetime'}).status_code == 409
        assert client.delete(base + '/devices/192.168.6.68').status_code == 200


def test_shared_sn_is_unique_and_updates_with_manual_configuration(tmp_path):
    store = LiveStore(tmp_path / 'live.sqlite3')
    first, second = '192.168.6.66', '192.168.6.67'
    store.configure(first, 'First OT3', gripper_sn='GRP123')
    assert store.public()['devices'][0]['linked_gripper_sn'] == 'GRP123'
    store.configure(second, 'Second OT3', gripper_sn='GRP123')
    assert all(device['linked_gripper_sn'] is None for device in store.public()['devices'])

    store.configure(second, 'Second OT3', gripper_sn='GRP456')
    assert {device['ip']: device['linked_gripper_sn'] for device in store.public()['devices']} == {
        first: 'GRP123', second: 'GRP456',
    }
