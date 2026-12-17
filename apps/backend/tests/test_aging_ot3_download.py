from pathlib import Path

import pytest

from modules.aging_validation.ot3_download import resolve_aging_robot_key_path


def resolve(tmp_path, dev=True, env=None):
    return resolve_aging_robot_key_path(is_dev_env=dev, api_root=tmp_path / 'api',
                                  home=tmp_path / 'home', server_default=tmp_path / 'server' / 'robot_key',
                                  environ=env or {})


def touch(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.touch()


def test_aging_local_fallbacks_prefer_local_home_key(tmp_path):
    ssh_key = tmp_path / 'home' / '.ssh' / 'robot_key'
    home_key = tmp_path / 'home' / 'robot_key'
    project_key = tmp_path / 'api' / 'auth-files' / 'robot_key'
    assert resolve(tmp_path) == str(ssh_key)
    touch(home_key)
    assert resolve(tmp_path) == str(home_key)
    touch(ssh_key)
    assert resolve(tmp_path) == str(ssh_key)
    touch(project_key)
    assert resolve(tmp_path) == str(ssh_key)


def test_server_ignores_all_local_keys_and_local_override(tmp_path):
    touch(tmp_path / 'api' / 'auth-files' / 'robot_key')
    touch(tmp_path / 'home' / '.ssh' / 'robot_key')
    assert resolve(tmp_path, dev=False, env={'PRODUCTION_PLATFORM_AGING_LOCAL_ROBOT_KEY_PATH': '/local/key'}) == str(tmp_path / 'server' / 'robot_key')


@pytest.mark.parametrize('dev,active,inactive', [
    (True, 'LOCAL', 'SERVER'), (False, 'SERVER', 'LOCAL'),
])
def test_active_profile_override_wins_and_never_falls_back_when_missing(tmp_path, dev, active, inactive):
    env = {f'PRODUCTION_PLATFORM_AGING_{active}_ROBOT_KEY_PATH': '/chosen/missing-key',
           f'PRODUCTION_PLATFORM_AGING_{inactive}_ROBOT_KEY_PATH': '/wrong/key',
           'PRODUCTION_PLATFORM_ROBOT_KEY_PATH': '/legacy/key'}
    assert resolve(tmp_path, dev, env) == '/chosen/missing-key'
    env[f'PRODUCTION_PLATFORM_AGING_{active}_ROBOT_KEY_PATH'] = '  '
    assert resolve(tmp_path, dev, env) == str(tmp_path / ('home/.ssh/robot_key' if dev else 'server/robot_key'))


@pytest.mark.parametrize('dev', [True, False])
def test_home_expansion_for_explicit_path(tmp_path, dev):
    active = 'LOCAL' if dev else 'SERVER'
    assert resolve(tmp_path, dev, {f'PRODUCTION_PLATFORM_AGING_{active}_ROBOT_KEY_PATH': '~/keys/robot'}) == str(tmp_path / 'home' / 'keys' / 'robot')


def test_only_aging_passes_an_explicit_key_and_manual_client_keeps_default(monkeypatch):
    from modules.aging_validation import ot3_download
    from modules.robots.files import file_service
    calls = []
    class Client:
        def __init__(self, ip, **kwargs):
            calls.append((ip, kwargs))
    monkeypatch.setattr(ot3_download, 'OpentronsSshClient', Client)
    monkeypatch.setattr(file_service, 'OpentronsSshClient', Client)
    monkeypatch.setenv('PRODUCTION_PLATFORM_AGING_LOCAL_ROBOT_KEY_PATH', '/aging-only/key')
    monkeypatch.setattr(ot3_download.setting, 'IS_DEV_ENV', True)
    before = ot3_download.setting.ROBOT_KEY_PATH
    ot3_download.aging_ssh_client('192.168.6.66')
    file_service.OpentronsFileService('192.168.6.66')
    assert calls == [('192.168.6.66', {'key_path': '/aging-only/key'}), ('192.168.6.66', {})]
    assert ot3_download.setting.ROBOT_KEY_PATH == before


def test_aging_download_preserves_destination_and_uses_scoped_client(tmp_path, monkeypatch):
    from modules.aging_validation import ot3_download
    calls = []
    class Client:
        def download_path_to_local(self, source, destination):
            calls.append((source, destination))
            return {'files': 3, 'bytes': 100}
    monkeypatch.setattr(ot3_download, 'aging_ssh_client', lambda ip: Client())
    monkeypatch.setattr(ot3_download.setting, 'LIFETIME_TEST_DATA_DIR', str(tmp_path))
    result = ot3_download.download_to_server('192.168.6.66', '/data/testing_data/run-1', 'device66')
    assert calls == [('/data/testing_data/run-1', str(tmp_path / 'device66' / 'run-1'))]
    assert result['files'] == 3
    with pytest.raises(ValueError):
        ot3_download.download_to_server('192.168.6.66', '/data/testing_data/run-1', '../outside')


def test_aging_routes_are_separate_from_original_file_api(monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from api.routers import aging_ot3
    monkeypatch.setattr(aging_ot3.ot3_download, 'list_files', lambda ip, path: {'path': path, 'entries': []})
    app = FastAPI()
    app.include_router(aging_ot3.router)
    with TestClient(app) as client:
        assert client.get('/production/aging-validation/ot3/devices/192.168.6.66/files', params={'path': '/data/testing_data'}).status_code == 200
        assert client.get('/robots/192.168.6.66/files').status_code == 404
