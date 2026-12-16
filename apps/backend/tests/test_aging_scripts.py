from contextlib import contextmanager
from types import SimpleNamespace

import pytest

from modules.aging_validation.scripts import OUTPUT_LIMIT, ScriptRunner, ScriptStore, collect_output, inject


class Channel:
    def __init__(self, out=(b'ok\n',), err=(), code=0):
        self.out, self.err, self.code = list(out), list(err), code
        self.closed = False
    def recv_ready(self): return bool(self.out)
    def recv_stderr_ready(self): return bool(self.err)
    def recv(self, count): return self.out.pop(0)
    def recv_stderr(self, count): return self.err.pop(0)
    def exit_status_ready(self): return not self.out and not self.err
    def recv_exit_status(self): return self.code
    def close(self): self.closed = True


def test_output_drains_both_streams_before_exit_and_caps_memory():
    channel = Channel(out=[b'a' * 32768 for _ in range(10)], err=[b'failure\n'], code=2)
    code, streams, truncated, timed_out = collect_output(channel, 1)
    assert code == 2 and not timed_out
    assert len(streams[0]) == OUTPUT_LIMIT and streams[1] == 'failure\n'
    assert truncated and not channel.out


def test_timeout_closes_channel_and_preserves_partial_output():
    class HangingChannel(Channel):
        def exit_status_ready(self): return False
    clock = iter([0, 0, 2])
    channel = HangingChannel()
    code, streams, truncated, timed_out = collect_output(channel, 1, clock=lambda: next(clock), pause=lambda _: None)
    assert code is None and timed_out and channel.closed
    assert streams[0] == 'ok\n'


def test_environment_shell_quoting_never_executes_sn_text(tmp_path):
    import subprocess
    marker = tmp_path / 'must-not-exist'
    value = "SN'$(touch " + str(marker) + ")"
    result = subprocess.run(['sh', '-c', inject('printf "%s" "$GRIPPER_SN"', {'GRIPPER_SN': value})], capture_output=True, text=True)
    assert result.returncode == 0 and result.stdout == value
    assert not marker.exists()


def test_library_persists_and_does_not_share_device_command_storage(tmp_path):
    path = tmp_path / 'aging.sqlite3'
    store = ScriptStore(path)
    created = store.save_script('Test', 'date\nprintf done', tag='risk')
    restored = ScriptStore(path)
    assert restored.library()['custom_commands'][0]['command'] == 'date\nprintf done'
    restored.save_script('Renamed', 'date -u', script_id=created['id'])
    assert store.library()['custom_commands'][0]['name'] == 'Renamed'
    restored.delete_script(created['id'])
    assert store.library()['custom_commands'] == []
    with pytest.raises(KeyError): restored.delete_script(created['id'])
    with pytest.raises(ValueError): restored.save_script('', 'date')


def fake_runner(tmp_path):
    calls = []
    class Client:
        @contextmanager
        def connect(self):
            yield self, None
        def exec_command(self, command, **kwargs):
            calls.append(command)
            return None, SimpleNamespace(channel=Channel()), None
    return ScriptRunner(ScriptStore(tmp_path / 'scripts.sqlite3'), client_factory=lambda ip: Client()), calls


def test_execution_uses_scoped_client_device_values_and_idempotency(tmp_path):
    runner, calls = fake_runner(tmp_path)
    args = dict(owner='user-a', request_key='request', ips=['192.168.6.66', '192.168.6.66'], command='date',
                devices=[{'ip': '192.168.6.66', 'name': 'Lifetime 01', 'configured_gripper_sn': 'GRP123'}])
    result = runner.execute(**args)
    assert result['total'] == 1 and result['success_count'] == 1
    assert result['results'][0]['environment']['GRIPPER_SN'] == 'GRP123'
    assert result['results'][0]['environment']['DATE_TIMEZONE'] == 'Asia/Shanghai'
    assert 'MACHINE_NAME=' in calls[0]
    runner.execute(**args)
    assert len(calls) == 1, 'HTTP retry must not run the command a second time'
    assert len(runner.store.history('user-a')) == 1
    assert runner.store.history('user-b') == []
    changed = runner.execute(**{**args, 'command': 'date -u'})
    assert changed['results'][0]['error'] == 'request_changed'


def test_per_ip_lock_shared_between_workers_and_request_validation(tmp_path):
    runner, calls = fake_runner(tmp_path)
    runner.store.reserve('user-a', 'in-flight', '192.168.6.66', 'date', 30, {})
    result = runner.execute(owner='user-b', request_key='new', ips=['192.168.6.66'], command='date')
    assert result['results'][0]['error'] == 'device_busy' and not calls
    for command in ['', 'abc\x00def', 'x' * 20001]:
        with pytest.raises(ValueError): runner.execute(owner='a', request_key='b', ips=['192.168.6.66'], command=command)
    with pytest.raises(ValueError): runner.execute(owner='a', request_key='b', ips=['192.168.6.66; reboot'], command='date')


def test_one_device_failure_does_not_block_other_results(tmp_path):
    runner, calls = fake_runner(tmp_path)
    normal = runner.client_factory
    def factory(ip):
        if ip.endswith('67'): raise OSError('disconnected')
        return normal(ip)
    runner.client_factory = factory
    response = runner.execute(owner='a', request_key='batch', ips=['192.168.6.66', '192.168.6.67'], command='date')
    assert [result['ip'] for result in response['results']] == ['192.168.6.66', '192.168.6.67']
    assert response['success_count'] == 1
    assert response['results'][1]['error'] == 'OSError'


def test_script_routes_use_authenticated_owner_and_aging_service(tmp_path, monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from api.routers import aging_ot3
    from modules.auth.dependencies import require_authenticated_user
    runner, calls = fake_runner(tmp_path)
    monkeypatch.setattr(aging_ot3, 'script_runner', lambda: runner)
    monkeypatch.setattr(aging_ot3, 'live_monitor', lambda: SimpleNamespace(store=SimpleNamespace(public=lambda: {'devices': []})))
    app = FastAPI()
    app.include_router(aging_ot3.router)
    app.dependency_overrides[require_authenticated_user] = lambda: SimpleNamespace(id='real-user')
    with TestClient(app) as client:
        base = '/production/aging-validation/ot3/scripts'
        assert client.get(base).status_code == 200
        saved = client.post(base, json={'name': 'Read time', 'command': 'date'}).json()
        assert saved['source'] == 'custom'
        result = client.post(base + '/execute', json={'owner': 'spoof-user', 'request_key': 'k', 'ips': ['192.168.6.66'], 'command': 'date'})
        assert result.status_code == 200 and result.json()['success_count'] == 1
        assert len(runner.store.history('real-user')) == 1 and not runner.store.history('spoof-user')
        assert client.get(base + '/history').status_code == 200
        assert client.delete(base + '/' + saved['id']).status_code == 200
