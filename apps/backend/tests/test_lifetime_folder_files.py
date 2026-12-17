import asyncio
import io
import stat
from contextlib import contextmanager
from types import SimpleNamespace

import pytest

from modules.aging_validation.folder_files import LifetimeFolderFiles, parse_filename


NAMES = {
    'life': 'gripper_lifetime_test_run-26-11-25-01-19-51_force_20_SN-GRP123_progress-1_4_life.csv',
    'cap': 'gripper_robot_sensor_check_run-26-11-25-01-19-51_force_20_SN-GRP123_progress-1_4_cap.csv',
    'force': 'gripper_robot_force_check_run-26-11-25-01-19-51_SN-GRP123_force_20_progress-1_4_force.csv',
}


@pytest.mark.parametrize('kind', NAMES)
def test_filename_parser(kind):
    assert parse_filename(NAMES[kind]) == {'serial_number': 'GRP123', 'progress': '1/4 Lifetime',
                                          'test_type': kind, 'run': '26-11-25-01-19-51'}
    assert parse_filename(NAMES[kind].replace('26-11-25', '26-02-30')) is None
    assert parse_filename(NAMES[kind].replace(f'_{kind}.csv', f'_batch-round-1_{kind}.csv'))['batch'] == 'round-1'


def test_recursive_metadata_scan_and_verified_read(tmp_path):
    data = tmp_path / 'device' / 'run'
    data.mkdir(parents=True)
    for name in NAMES.values():
        (data / name).write_bytes(b'cycle,force\n1,20\n')
    (data / 'ignore.txt').write_text('other data')
    (data / 'legacy.csv').write_text('legacy data')
    folder = LifetimeFolderFiles(tmp_path)
    assert folder.folders()['folders'] == [{'name': 'device', 'path': 'device'}]
    result = folder.scan('device')
    assert len(result['files']) == 4
    selected = next(item for item in result['files'] if item['name'] == NAMES['life'])
    args = dict(relative=selected['relative_path'], size=selected['size'], modified_ns=selected['modified_ns'],
                serial_number='GRP123', progress='1/4 Lifetime', test_type='life')
    assert folder.read(**args) == (NAMES['life'], b'cycle,force\n1,20\n')
    with pytest.raises(ValueError, match='不匹配'):
        folder.read(**{**args, 'serial_number': 'GRP1234'})
    with pytest.raises(ValueError, match='不匹配'):
        folder.read(**{**args, 'progress': '1/2 Lifetime'})
    (data / NAMES['life']).write_bytes(b'changed')
    with pytest.raises(ValueError, match='变化'):
        folder.read(**args)


def test_paths_are_limited_to_data_root_and_symlinks_ignored(tmp_path):
    root = tmp_path / 'root'
    root.mkdir()
    outside = tmp_path / 'outside'
    outside.mkdir()
    (outside / NAMES['life']).write_text('private')
    (root / 'link').symlink_to(outside, target_is_directory=True)
    folder = LifetimeFolderFiles(root)
    assert folder.scan()['files'] == []
    assert folder.folders()['folders'] == []
    for path in ['../outside', str(outside), 'link', r'..\outside']:
        with pytest.raises(ValueError): folder.resolve(path)


def test_server_upload_route_reads_only_selected_file_then_starts_existing_job(tmp_path, monkeypatch):
    from api.routers import gripper_pmi_lifetime as routes
    path = tmp_path / NAMES['force']
    path.write_bytes(b'force\n20\n')
    store = LifetimeFolderFiles(tmp_path)
    file = store.scan()['files'][0]
    calls = []
    class Jobs:
        def start(self, owner, key, params, content):
            calls.append((owner, key, params, content))
            return {'id': 'job-test', 'status': 'queued'}
    monkeypatch.setattr(routes, 'LifetimeFolderFiles', lambda: store)
    monkeypatch.setattr(routes, 'lifetime_upload_jobs', lambda: Jobs())
    request = routes.FolderUploadRequest(relative_path=file['relative_path'], size=file['size'], modified_ns=file['modified_ns'],
                                         serial_number='GRP123', progress='1/4 Lifetime', test_type='force', request_key='stable-id')
    result = asyncio.run(routes.start_folder_upload(request, SimpleNamespace(id='owner')))
    assert result['id'] == 'job-test'
    assert calls[0][0:2] == ('owner', 'stable-id')
    assert calls[0][2]['filename'] == NAMES['force']
    assert calls[0][3] == b'force\n20\n'


def test_http_folder_metadata_and_local_filename_validation(tmp_path, monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from api.routers import gripper_pmi_lifetime as routes
    from modules.auth.dependencies import require_platform_access
    (tmp_path / NAMES['life']).write_text('cycle\n1\n')
    monkeypatch.setattr(routes, 'LifetimeFolderFiles', lambda: LifetimeFolderFiles(tmp_path))
    app = FastAPI()
    app.include_router(routes.router)
    app.dependency_overrides[require_platform_access] = lambda: SimpleNamespace(id='owner')
    base = '/production/aging-validation/gripper-pmi-lifetime'
    with TestClient(app) as client:
        response = client.get(base + '/folder-files')
        assert response.status_code == 200
        assert response.json()['files'][0]['name'] == NAMES['life']
        assert client.get(base + '/folder-files', params={'path': '../outside'}).status_code == 422
        response = client.post(base + '/upload-jobs', files={'config_file': (NAMES['life'], b'cycle\n1\n')},
                               data={'serial_number': 'WRONG-SN', 'progress': '1/4 Lifetime', 'test_type': 'life', 'request_key': 'test'})
        assert response.status_code == 422
        assert '不匹配' in response.json()['detail']


def test_ot3_scan_and_upload_use_only_configured_device_and_selected_csv(tmp_path, monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from api.routers import gripper_pmi_lifetime as routes
    from modules.aging_validation import ot3_files
    from modules.auth.dependencies import require_platform_access

    root = '/data/testing_data'
    folder = root + '/run'
    target = folder + '/' + NAMES['force']
    data = b'force\n20\n'
    read_paths = []
    attrs = {
        root: SimpleNamespace(st_mode=stat.S_IFDIR),
        folder: SimpleNamespace(filename='run', st_mode=stat.S_IFDIR),
        root + '/link': SimpleNamespace(filename='link', st_mode=stat.S_IFLNK),
        target: SimpleNamespace(filename=NAMES['force'], st_mode=stat.S_IFREG, st_size=len(data), st_mtime=20),
        folder + '/legacy.csv': SimpleNamespace(filename='legacy.csv', st_mode=stat.S_IFREG, st_size=10, st_mtime=20),
    }

    class Sftp:
        def get_channel(self):
            return SimpleNamespace(settimeout=lambda timeout: None)

        def lstat(self, path):
            return attrs[path]

        def listdir_attr(self, path):
            return [item for child, item in attrs.items() if child.rsplit('/', 1)[0] == path]

        def open(self, path, mode):
            read_paths.append(path)
            stream = io.BytesIO(data)
            stream.stat = lambda: attrs[path]
            return stream

        @contextmanager
        def connect(self):
            yield None, self

    ip = '192.168.6.66'
    from modules.aging_validation.live_progress import LiveStore
    store = LiveStore(tmp_path / 'live.sqlite3')
    store.configure(ip, 'Test OT3', gripper_sn='GRP123')
    monitor = SimpleNamespace(store=store)
    monkeypatch.setattr(ot3_files, 'live_monitor', lambda: monitor)
    monkeypatch.setattr(ot3_files, 'aging_ssh_client', lambda selected: Sftp())
    from modules.aging_validation.upload_jobs import LifetimeUploadJobs
    processed = []
    def record_upload(**kwargs):
        processed.append((kwargs['filename'], kwargs['content']))
        return {'rows_written': 2}
    jobs = LifetimeUploadJobs(tmp_path / 'jobs.sqlite3', driver_factory=object, upload=record_upload)
    monkeypatch.setattr(routes, 'lifetime_upload_jobs', lambda: jobs)
    app = FastAPI()
    app.include_router(routes.router)
    app.dependency_overrides[require_platform_access] = lambda: SimpleNamespace(id='owner')
    base = '/production/aging-validation/gripper-pmi-lifetime'
    try:
        with TestClient(app) as client:
            assert client.get(base + '/ot3-devices').json() == [
                {'ip': ip, 'name': 'Test OT3', 'linked_gripper_sn': 'GRP123'},
            ]
            assert client.get(base + '/ot3-folders', params={'ip': ip}).json()['folders'] == [{'name': 'run', 'path': 'run'}]
            assert client.get(base + '/ot3-folders', params={'ip': '192.168.6.67'}).status_code == 422
            assert client.get(base + '/ot3-folder-files', params={'ip': ip, 'path': 'link'}).status_code == 422
            assert client.get(base + '/ot3-folder-files', params={'ip': ip, 'path': '../logs'}).status_code == 422
            files = client.get(base + '/ot3-folder-files', params={'ip': ip}).json()['files']
            file, = files
            assert file['name'] == NAMES['force'] and read_paths == []
            all_csv = client.get(base + '/ot3-folder-files', params={'ip': ip, 'all_csv': True}).json()['files']
            assert {item['name'] for item in all_csv} == {NAMES['force'], 'legacy.csv'}
            request = {**file, 'ip': ip, 'serial_number': 'GRP123', 'test_type': 'force',
                       'progress': '1/4 Lifetime', 'request_key': 'stable-key'}
            assert client.post(base + '/ot3-upload-jobs', json={**request, 'serial_number': 'WRONG'}).status_code == 409
            stale = client.post(base + '/ot3-upload-jobs', json={**request, 'modified_at': 19, 'request_key': 'stale'})
            assert stale.status_code == 202
            jobs.executor.submit(lambda: None).result(timeout=3)
            assert '重新扫描' in jobs.get(stale.json()['id'], 'owner')['error']
            assert read_paths == []
            response = client.post(base + '/ot3-upload-jobs', json=request)
            assert response.status_code == 202
            job = response.json()
            assert client.post(base + '/ot3-upload-jobs', json=request).json()['id'] == job['id']
            jobs.executor.submit(lambda: None).result(timeout=3)
            assert jobs.get(job['id'], 'owner')['status'] == 'success'
            assert processed == [(NAMES['force'], data)]
            assert read_paths == [target]
    finally:
        jobs.executor.shutdown(wait=True)
