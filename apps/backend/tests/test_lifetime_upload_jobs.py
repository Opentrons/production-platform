import json
import time
from threading import Event

import pytest

from modules.aging_validation.upload_jobs import LifetimeUploadJobs


PARAMS = dict(serial_number='SN-1', test_type='life', progress='1/4 Lifetime', mode='Fast',
              next_start_at='2026-12-01T10:00', filename='life.csv')


def terminal(jobs, job_id, owner='user-1'):
    for _ in range(300):
        job = jobs.get(job_id, owner)
        if job['status'] in ('success', 'error'):
            return job
        time.sleep(.01)
    pytest.fail('Job did not finish')


def test_successful_aging_upload_invalidates_its_dashboard(tmp_path, monkeypatch):
    invalidated = []
    monkeypatch.setattr('modules.aging_validation.upload_jobs.invalidate_dashboard', invalidated.append)
    jobs = LifetimeUploadJobs(tmp_path / 'jobs.sqlite3', driver_factory=object,
                              upload=lambda **kwargs: {'rows_written': 1, 'spreadsheet_id': 'report-id'})
    try:
        job = jobs.start('user-1', 'invalidate-report', PARAMS, b'csv')
        assert terminal(jobs, job['id'])['status'] == 'success'
        assert invalidated == ['report-id']
    finally:
        jobs.executor.shutdown(wait=True)


def test_failure_survives_new_service_and_retry_resumes_checkpoint(tmp_path):
    starts = []
    def fake_upload(*, write_state, on_progress, **kwargs):
        starts.append(write_state.confirmed_rows)
        if write_state.confirmed_rows == 0:
            write_state.confirmed_rows = 2
            on_progress(2, 4)
            raise TimeoutError('The write operation timed out')
        write_state.confirmed_rows = 4
        write_state.finished = True
        on_progress(4, 4)
        return {'rows_written': 4}
    path = tmp_path / 'jobs.sqlite3'
    jobs = LifetimeUploadJobs(path, driver_factory=object, upload=fake_upload)
    job = jobs.start('user-1', 'request-1', PARAMS, b'csv')
    assert terminal(jobs, job['id'])['rows_written'] == 2
    jobs.executor.shutdown(wait=True)
    restored = LifetimeUploadJobs(path, driver_factory=object, upload=fake_upload)
    try:
        restored.retry(job['id'], 'user-1')
        final = terminal(restored, job['id'])
        assert final['status'] == 'success'
        assert starts == [0, 2]
        assert final['result'] == {'rows_written': 4}
        with restored.connect() as db:
            assert db.execute('SELECT LENGTH(content) FROM jobs WHERE id=?', (job['id'],)).fetchone()[0] == 0
        with pytest.raises(KeyError): restored.get(job['id'], 'other-user')
        with pytest.raises(KeyError): restored.retry(job['id'], 'other-user')
    finally:
        restored.executor.shutdown(wait=True)


def test_idempotent_submit_and_duplicate_target_guard(tmp_path):
    gate = Event()
    def fake_upload(**kwargs):
        assert gate.wait(3)
        return {'rows_written': 1}
    jobs = LifetimeUploadJobs(tmp_path / 'jobs.sqlite3', driver_factory=object, upload=fake_upload)
    try:
        job = jobs.start('user-1', 'stable-key', PARAMS, b'csv')
        assert jobs.start('user-1', 'stable-key', PARAMS, b'csv')['id'] == job['id']
        with pytest.raises(ValueError): jobs.start('user-1', 'stable-key', PARAMS, b'different csv')
        with pytest.raises(ValueError): jobs.start('user-1', 'new-key', PARAMS, b'csv')
        with pytest.raises(ValueError): jobs.start('other-user', 'another-key', PARAMS, b'csv')
    finally:
        gate.set()
        jobs.executor.shutdown(wait=True)


def test_newer_upload_invalidates_old_partial_checkpoint(tmp_path):
    seen = []
    def fake_upload(*, write_state, **kwargs):
        seen.append(write_state.confirmed_rows)
        if len(seen) == 1:
            write_state.confirmed_rows = 2
            raise TimeoutError('fail after first block')
        return {'rows_written': 4}
    jobs = LifetimeUploadJobs(tmp_path / 'jobs.sqlite3', driver_factory=object, upload=fake_upload)
    try:
        old = jobs.start('user-1', 'old-key', PARAMS, b'csv')
        assert terminal(jobs, old['id'])['status'] == 'error'
        newer = jobs.start('user-1', 'new-key', PARAMS, b'new csv')
        assert terminal(jobs, newer['id'])['status'] == 'success'
        jobs.retry(old['id'], 'user-1')
        assert terminal(jobs, old['id'])['status'] == 'success'
        assert seen == [0, 0, 0]
    finally:
        jobs.executor.shutdown(wait=True)


def test_upload_review_detects_changed_target_and_records_previous_batch(tmp_path):
    filename = 'gripper_robot_force_check_run-26-11-25-01-19-51_SN-SN-1_force_20_progress-1_4_force.csv'
    params = dict(PARAMS, test_type='force', filename=filename)

    class Sheets:
        data = [['old data']]

        def get_sheet_metadata(self, *args, **kwargs):
            return [{'title': 'SN-1'}, {'title': '1/4-force-SN-1', 'sheetId': 2,
                    'gridProperties': {'rowCount': 100, 'columnCount': 5}}]

        def column_name(self, index):
            assert index == 5
            return 'E'

        def read_spreadsheet_ranges(self, spreadsheet, ranges):
            assert ranges == ["'1/4-force-SN-1'!A1:E32"]
            return [self.data]

    driver = Sheets()
    wrote = []
    jobs = LifetimeUploadJobs(tmp_path / 'jobs.sqlite3', driver_factory=lambda: driver,
                              upload=lambda **kwargs: (wrote.append(kwargs['filename']) or {'rows_written': 1}))
    try:
        review, = jobs.review(driver, [params])
        assert review['occupied'] and review['previous_file'] is None
        driver.data = [['replaced after preview']]
        stale = jobs.start('user-1', 'stale', dict(params, review_token=review['review_token']), b'csv')
        assert terminal(jobs, stale['id'])['status'] == 'error'
        assert wrote == []
        review, = jobs.review(driver, [params])
        current = jobs.start('user-1', 'current', dict(params, review_token=review['review_token']), b'csv')
        assert terminal(jobs, current['id'])['status'] == 'success'
        assert wrote == [filename]
        new_review, = jobs.review(driver, [params])
        assert new_review['previous_run'] == '26-11-25-01-19-51'
        assert [entry['filename'] for entry in jobs.list('user-1')] == [filename, filename]
        assert jobs.list('other-user') == []
        with pytest.raises(ValueError, match='重新预览'):
            jobs.retry(stale['id'], 'user-1')
    finally:
        jobs.executor.shutdown(wait=True)


def test_http_submission_returns_job_and_enforces_owner(tmp_path, monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from types import SimpleNamespace
    from api.routers import gripper_pmi_lifetime as routes
    from modules.auth.dependencies import require_platform_access
    gate = Event()
    jobs = LifetimeUploadJobs(tmp_path / 'jobs.sqlite3', driver_factory=object,
                              upload=lambda **kwargs: (gate.wait(3) and {'rows_written': 2}))
    monkeypatch.setattr(routes, 'lifetime_upload_jobs', lambda: jobs)
    app = FastAPI()
    app.include_router(routes.router)
    identity = {'id': 'user-1'}
    app.dependency_overrides[require_platform_access] = lambda: SimpleNamespace(id=identity['id'])
    base = '/production/aging-validation/gripper-pmi-lifetime/upload-jobs'
    try:
        with TestClient(app) as client:
            response = client.post(base, data={**PARAMS, 'request_key': 'http-key'},
                                   files={'config_file': ('life.csv', b'cycle,force\n1,20\n', 'text/csv')})
            assert response.status_code == 202
            job_id = response.json()['id']
            assert response.json()['status'] in ('queued', 'uploading')
            assert client.get(f'{base}/{job_id}').status_code == 200
            identity['id'] = 'other-user'
            assert client.get(f'{base}/{job_id}').status_code == 404
            assert client.post(f'{base}/{job_id}/retry').status_code == 404
    finally:
        gate.set()
        jobs.executor.shutdown(wait=True)


def test_files_are_serial_and_reuse_worker_client(tmp_path):
    gate, entered = Event(), Event()
    clients, created = [], []
    def factory():
        driver = object()
        created.append(driver)
        return driver
    def upload(*, driver, **kwargs):
        clients.append(driver)
        entered.set()
        assert gate.wait(3)
        return {'rows_written': 1}
    jobs = LifetimeUploadJobs(tmp_path / 'jobs.sqlite3', driver_factory=factory, upload=upload)
    try:
        first = jobs.start('user-1', 'first', PARAMS, b'one')
        assert entered.wait(1)
        second = jobs.start('user-1', 'second', {**PARAMS, 'serial_number': 'SN-2'}, b'two')
        assert jobs.get(second['id'], 'user-1')['status'] == 'queued'
        gate.set()
        assert terminal(jobs, first['id'])['status'] == 'success'
        assert terminal(jobs, second['id'])['status'] == 'success'
        assert len(created) == 1
        assert clients == [created[0], created[0]]
    finally:
        gate.set()
        jobs.executor.shutdown(wait=True)


def test_same_workbook_is_serial_across_service_instances(tmp_path):
    gate, entered = Event(), Event()
    def upload(**kwargs):
        entered.set()
        assert gate.wait(3)
        return {'rows_written': 1}
    path = tmp_path / 'jobs.sqlite3'
    first = LifetimeUploadJobs(path, driver_factory=object, upload=upload)
    other = LifetimeUploadJobs(path, driver_factory=object, upload=upload)
    try:
        a = first.start('user-1', 'a', PARAMS, b'a')
        assert entered.wait(1)
        b = other.start('user-1', 'b', {**PARAMS, 'serial_number': 'SN-2'}, b'b')
        assert not other._claim(b['id'])
        assert other.get(b['id'], 'user-1')['status'] == 'queued'
        gate.set()
        assert terminal(first, a['id'])['status'] == 'success'
        assert terminal(other, b['id'])['status'] == 'success'
    finally:
        gate.set()
        first.executor.shutdown(wait=True)
        other.executor.shutdown(wait=True)


def test_lifetime_client_reads_reference_proxy_without_changing_environment(tmp_path, monkeypatch):
    import os
    from modules.aging_validation import upload_jobs as module
    path = tmp_path / 'proxy.json'
    path.write_text(json.dumps({'proxy': 'http://reference-proxy:8080'}))
    monkeypatch.setattr(module, 'LIFETIME_GOOGLE_PROXY_CONFIG', str(path))
    env_before = dict(os.environ)
    client = module.lifetime_google_driver()
    assert client._proxy_override == 'http://reference-proxy:8080'
    assert dict(os.environ) == env_before
    path.write_text(json.dumps({'proxy': 'not-a-proxy'}))
    with pytest.raises(ValueError, match='代理配置无效'):
        module.lifetime_google_driver()
