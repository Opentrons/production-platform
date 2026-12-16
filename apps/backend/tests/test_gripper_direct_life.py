from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from modules.aging_validation.folder_files import LifetimeFolderFiles
from modules.aging_validation.upload_jobs import LifetimeUploadJobs
from modules.gripper_pmi_lifetime import upload_config
from test_lifetime_upload import RecordingDriver
from test_lifetime_upload_jobs import terminal

SN = 'GRPV1220240529004'
NAME = f'gripper_lifetime_test_run-26-11-25-01-19-51_force_20_SN-{SN}_progress-1_4_life.csv'
CONTENT = b'timestamp,cycle,gripper,action\n0,1,OTHER-SN,Drop\n'
PARAMS = dict(serial_number=SN, progress='1/4 Lifetime', test_type='life', mode='Fast',
              next_start_at='2026-12-01T10:00', filename=NAME)


def test_life_ignores_legacy_preview_and_completion_checks(tmp_path, monkeypatch):
    driver = RecordingDriver()
    def forbidden(*_, **__):
        pytest.fail('Manual life must not preview or validate completion')
    monkeypatch.setattr('modules.aging_validation.run_review.validate_manual_life', forbidden)
    jobs = LifetimeUploadJobs(tmp_path / 'jobs.sqlite3', driver_factory=lambda: driver)
    monkeypatch.setattr(jobs, 'review', forbidden)
    try:
        result = jobs.start('owner', 'direct', {**PARAMS, 'review_token': '0' * 64,
                                               'allow_unverified': False}, CONTENT)
        job = terminal(jobs, result['id'], 'owner')
        assert job['status'] == 'success'
        assert driver.sources == [(f'1/4-life-{SN}', [['timestamp', 'cycle', 'gripper', 'action'], ['0', '1', 'OTHER-SN', 'Drop']])]
        assert driver.updates[0][f"'{SN}'!L10"] == '2026-12-01 10:00'
        assert driver.updates[0][f"'{SN}'!M10"] == '2026-12-09 14:19:12'
    finally:
        jobs.executor.shutdown(wait=True)


@pytest.mark.parametrize('source', ['local', 'server', 'ot3'])
@pytest.mark.parametrize(('kind', 'direct_choice'), [('life',False), ('life',True), ('cap',True), ('force',True)])
def test_all_manual_sources_upload_life_directly(tmp_path, monkeypatch, source, direct_choice, kind):
    from api.routers import gripper_pmi_lifetime as routes
    from modules.auth.dependencies import require_platform_access
    from modules.aging_validation import upload_jobs
    driver = RecordingDriver()
    jobs = LifetimeUploadJobs(tmp_path / 'jobs.sqlite3', driver_factory=lambda: driver)
    name = 'arbitrary-life.csv' if direct_choice else NAME
    path = tmp_path / name
    path.write_bytes(b'old')
    files = LifetimeFolderFiles(tmp_path)
    scanned = next(f for f in files.scan()['files'] if f['name'] == name)
    path.write_bytes(CONTENT)  # Changed after scanning; direct life reads current content.
    monkeypatch.setattr(routes, 'LifetimeFolderFiles', lambda: files)
    monkeypatch.setattr(routes, 'lifetime_upload_jobs', lambda: jobs)
    reads = []
    class Ot3:
        def __init__(self, ip):
            assert ip == '192.168.6.66'
        def read(self, *args, **kwargs):
            assert kwargs['stable'] is False
            assert kwargs['match_identity'] is not direct_choice
            reads.append(args)
            return CONTENT
    monkeypatch.setattr(routes, 'LifetimeOt3Files', Ot3)
    monkeypatch.setattr(upload_jobs, 'LifetimeOt3Files', Ot3)
    app = FastAPI()
    app.include_router(routes.router)
    app.dependency_overrides[require_platform_access] = lambda: SimpleNamespace(id='owner')
    client = TestClient(app)
    base = '/production/aging-validation/gripper-pmi-lifetime'
    data = {**PARAMS, 'test_type': kind, 'next_start_at': PARAMS['next_start_at'] if kind == 'life' else '',
            'request_key': source, 'review_token': '0' * 64, 'direct_life': direct_choice}
    try:
        if source == 'local':
            response = client.post(base + '/upload-jobs', data=data, files={'config_file': (name, CONTENT, 'text/csv')})
        elif source == 'server':
            response = client.post(base + '/folder-upload-jobs', json={**data, **scanned})
        else:
            response = client.post(base + '/ot3-upload-jobs', json={**data, 'ip': '192.168.6.66',
                                   'relative_path': f'run/{name}', 'size': 3, 'modified_at': 1})
        assert response.status_code == 202, response.text
        job = terminal(jobs, response.json()['id'], 'owner')
        assert job['status'] == 'success', job
        assert job['result']['next_end_at'] == ('2026-12-09 14:19:12' if kind == 'life' else None)
        assert job['result']['source_sheet'] == f'1/4-{kind}-{SN}'
        if kind != 'life': assert not driver.updates
        assert len(driver.sources) == 1
        if source == 'ot3':
            assert len(reads) == 1
    finally:
        jobs.executor.shutdown(wait=True)


@pytest.mark.parametrize('kind', ['cap', 'force'])
def test_direct_measurement_ignores_stale_review_and_writes_only_chosen_target(tmp_path, monkeypatch, kind):
    driver = RecordingDriver()
    jobs = LifetimeUploadJobs(tmp_path / 'direct.sqlite3', driver_factory=lambda: driver)
    monkeypatch.setattr(jobs, 'review', lambda *_: pytest.fail('Direct measurement must not preview'))
    try:
        job = jobs.start('owner','direct', {**PARAMS, 'test_type':kind,'direct_life':True,
            'filename':'arbitrary.csv','next_start_at':'','review_token':'0'*64}, CONTENT)
        result = terminal(jobs, job['id'], 'owner')
        assert result['status'] == 'success'
        assert result['result']['source_sheet'] == f'1/4-{kind}-{SN}'
        assert not driver.updates
    finally: jobs.executor.shutdown(wait=True)


def test_ot3_direct_life_reads_current_file_after_scan_changes():
    import io
    import stat
    from contextlib import contextmanager
    from modules.aging_validation.ot3_files import LifetimeOt3Files
    class Sftp:
        def get_channel(self):
            return SimpleNamespace(settimeout=lambda *_: None)
        def lstat(self, path):
            if path.endswith('.csv'):
                return SimpleNamespace(st_mode=stat.S_IFREG, st_size=len(CONTENT), st_mtime=200)
            return SimpleNamespace(st_mode=stat.S_IFDIR)
        def open(self, path, mode):
            stream = io.BytesIO(CONTENT)
            stream.stat = lambda: self.lstat(path)
            return stream
        @contextmanager
        def connect(self):
            yield None, self
    reader = LifetimeOt3Files.__new__(LifetimeOt3Files)
    reader.client = Sftp()
    args = dict(relative=f'run/{NAME}', size=3, modified_at=1,
                serial_number=SN, progress='1/4 Lifetime', test_type='life')
    with pytest.raises(ValueError, match='扫描后发生变化'):
        reader.read(**args)
    assert reader.read(**args, stable=False) == CONTENT
