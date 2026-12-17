from __future__ import annotations

import csv
import io
import time

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from types import SimpleNamespace

from modules.ot3_pmi.reports import MODES, STAGES
from test_ot3_pmi import SID
from test_ot3_pmi_automation import environment, high_csv
from test_aging_workspace import csv_bytes


def finish(uploads, identifier):
    deadline = time.monotonic() + 3
    while time.monotonic() < deadline:
        job = uploads.get('alice', identifier)
        if job['status'] != 'running':
            return job
        time.sleep(0.01)
    pytest.fail('Upload did not finish')


@pytest.mark.parametrize('mode', MODES)
def test_direct_upload_needs_only_matching_target_and_identity(environment, monkeypatch, mode):
    e = environment
    reports = e.uploads.reports()
    monkeypatch.setattr(reports, 'load', lambda *_: pytest.fail('Dashboard load is not required'))
    monkeypatch.setattr(reports, '_fetch', lambda *_: pytest.fail('Dashboard parsing is not required'))
    # Missing report headers/formulas must not prevent writing a matching raw sheet.
    monkeypatch.setattr(reports.driver, 'read_spreadsheet_ranges', lambda *_: [[]])
    monkeypatch.setattr('modules.ot3_pmi.monitor.PmiReader.sample', lambda *_: pytest.fail('No process-state gate'))
    content = high_csv() if mode == MODES[1] else csv_bytes()
    rows = list(csv.reader(io.StringIO(content.decode())))
    rows[10][0] = '999'  # No continuity, time, data quality, or target-cycle gate.
    rows[10][1] = 'unfinished'
    out = io.StringIO()
    csv.writer(out).writerows(rows[:11])
    result = e.uploads.upload('alice', SID, 1001, STAGES[0], mode, out.getvalue().encode(), 'data_progress-1_4.csv')
    assert finish(e.uploads, result['id'])['status'] == 'success'
    assert e.writes == [('raw', (SID, f'1/4-RL1-{mode}', rows[:11]))]


@pytest.mark.parametrize(('device', 'mode', 'filename', 'error'), [
    ('RL2', MODES[0], 'data.csv', 'csv_device_or_mode_mismatch'),
    ('RL1', MODES[1], 'data.csv', 'csv_device_or_mode_mismatch'),
    ('RL1', MODES[0], 'data_progress-1_2.csv', 'csv_stage_mismatch'),
])
def test_direct_upload_rejects_identity_mismatch(environment, device, mode, filename, error):
    with pytest.raises(ValueError, match=error):
        environment.uploads.upload('alice', SID, 1001, STAGES[0], MODES[0],
                                   csv_bytes(device=device, mode=mode), filename)
    assert not environment.writes


def test_target_missing_is_not_written(environment):
    with pytest.raises(ValueError, match='report_target_missing'):
        environment.uploads.upload('alice', SID, 999, STAGES[0], MODES[0], csv_bytes(), 'data.csv')
    assert not environment.writes


def test_local_and_remote_endpoints_submit_without_preview(environment, monkeypatch):
    from api.routers import ot3_pmi as router
    from modules.auth.dependencies import require_platform_access
    monkeypatch.setattr('modules.ot3_pmi.uploads.pmi_uploads', lambda: environment.uploads)
    monkeypatch.setattr('modules.ot3_pmi.uploads.machine_files', lambda *_, **__: csv_bytes())
    app = FastAPI()
    app.include_router(router.router)
    app.dependency_overrides[require_platform_access] = lambda: SimpleNamespace(id='alice')
    client = TestClient(app)
    base = '/production/aging-validation/ot3-pmi/uploads'
    assert client.get(base + '/targets', params={'source': SID}).status_code == 200
    params = dict(source=SID, sheet_id=1001, stage=STAGES[0], mode=MODES[0])
    response = client.post(base, data=params, files={'file': ('data.csv', csv_bytes(), 'text/csv')})
    assert response.status_code == 202
    assert finish(environment.uploads, response.json()['id'])['status'] == 'success'
    response = client.post(base + '/remote', json={**params, 'ip': '192.168.6.244',
                           'path': 'run/data.csv', 'size': 1, 'modified_at': 1})
    assert response.status_code == 202
    assert finish(environment.uploads, response.json()['id'])['status'] == 'success'


def test_targets_and_upload_work_without_summary_or_device_report(environment, monkeypatch):
    driver = environment.uploads.reports().driver
    original = driver.get_sheet_metadata(SID)
    monkeypatch.setattr(driver, 'get_sheet_metadata', lambda _: [s for s in original if s['title'].startswith('1/4-')])
    targets = environment.uploads.targets(SID)
    device = next(d for d in targets['devices'] if d['name'] == 'RL1')
    result = environment.uploads.upload('alice', SID, device['sheet_id'], STAGES[0], MODES[0], csv_bytes(), 'data.csv')
    assert finish(environment.uploads, result['id'])['status'] == 'success'


def test_direct_upload_updates_matching_report_status(environment):
    result = environment.uploads.upload('alice', SID, 1001, STAGES[1], MODES[0], csv_bytes(), 'data.csv')
    assert finish(environment.uploads, result['id'])['status'] == 'success'
    assert environment.writes[0][1][1] == '1/2-RL1-low_throughput'
    assert environment.writes[1] == ('completed', (SID, {"'RL1'!A10": 'Completed'}))


@pytest.mark.parametrize(('next_mode', 'row', 'end'), [
    ('low_throughput', 10, '2026-12-15 09:36:00'),
    ('high_throughput_1000', 11, '2026-12-14 03:07:12'),
])
def test_completion_time_writes_only_selected_next_stage(environment, next_mode, row, end):
    result = environment.uploads.upload('alice', SID, 1001, STAGES[0], MODES[0], csv_bytes(),
                                       'data.csv', '2026-12-08T12:00:00+08:00', next_mode)
    job = finish(environment.uploads, result['id'])
    assert job['status'] == 'success'
    assert job['next_schedule']['stage'] == STAGES[1]
    assert environment.writes[1] == ('completed', (SID, {
        "'RL1'!A8": 'Completed',
        f"'RL1'!M{row}": '2026-12-08 12:00:00',
        f"'RL1'!N{row}": end,
    }))


def test_schedule_normalizes_timezone_and_crosses_year():
    from modules.ot3_pmi.schedule import next_stage_schedule
    result = next_stage_schedule(STAGES[2], '2026-12-28T04:00:00Z', MODES[0])
    assert result == dict(stage=STAGES[3], mode=MODES[0], start='2026-12-28 12:00:00', end='2027-01-04 09:36:00')
    assert next_stage_schedule(STAGES[-1]) is None


@pytest.mark.parametrize(('stage', 'completed', 'mode', 'error'), [
    (STAGES[-1], '2026-12-08T12:00:00+08:00', MODES[0], 'next_stage_unavailable'),
    (STAGES[0], '2026-12-08T12:00:00', MODES[0], 'invalid_completion_time'),
    (STAGES[0], 'invalid', MODES[0], 'invalid_completion_time'),
    (STAGES[0], '2026-12-08T12:00:00+08:00', 'invalid', 'invalid_next_mode'),
])
def test_invalid_schedule_does_not_create_upload(environment, stage, completed, mode, error):
    with pytest.raises(ValueError, match=error):
        environment.uploads.upload('alice', SID, 1001, stage, MODES[0], csv_bytes(), 'data.csv', completed, mode)
    assert not environment.uploads.list('alice')


def test_missing_next_stage_date_columns_fails_before_raw_write(environment, monkeypatch):
    monkeypatch.setattr(environment.uploads.reports().driver, 'read_spreadsheet_ranges', lambda *_: [[]])
    result = environment.uploads.upload('alice', SID, 1001, STAGES[0], MODES[0], csv_bytes(),
                                       'data.csv', '2026-12-08T12:00:00+08:00', MODES[0])
    job = finish(environment.uploads, result['id'])
    assert job['status'] == 'failed' and job['error'] == 'next_stage_dates_missing'
    assert not environment.writes


@pytest.mark.parametrize('remote', [False, True])
def test_upload_endpoint_keeps_next_stage_dates(environment, monkeypatch, remote):
    from api.routers import ot3_pmi as router
    from modules.auth.dependencies import require_platform_access
    monkeypatch.setattr('modules.ot3_pmi.uploads.pmi_uploads', lambda: environment.uploads)
    monkeypatch.setattr('modules.ot3_pmi.uploads.machine_files', lambda *_, **__: csv_bytes())
    app = FastAPI()
    app.include_router(router.router)
    app.dependency_overrides[require_platform_access] = lambda: SimpleNamespace(id='alice')
    client = TestClient(app)
    params = dict(source=SID, sheet_id=1001, stage=STAGES[0], mode=MODES[0],
                  completed_at='2026-12-08T12:00:00+08:00', next_mode=MODES[1])
    base = '/production/aging-validation/ot3-pmi/uploads'
    if remote:
        response = client.post(base + '/remote', json={**params, 'ip': '192.168.6.244',
                               'path': 'run/data.csv', 'size': 1, 'modified_at': 1})
    else:
        response = client.post(base, data=params, files={'file': ('data.csv', csv_bytes(), 'text/csv')})
    assert response.status_code == 202
    job = finish(environment.uploads, response.json()['id'])
    assert job['status'] == 'success'
    assert job['next_schedule']['end'] == '2026-12-14 03:07:12'
    assert environment.writes[1][1][1]["'RL1'!M11"] == '2026-12-08 12:00:00'


@pytest.mark.parametrize('next_mode', [None, ''])
def test_completion_time_without_mode_leaves_next_dates_unchanged(environment, next_mode):
    result = environment.uploads.upload('alice', SID, 1001, STAGES[0], MODES[0], csv_bytes(),
                                       'data.csv', '2026-12-08T12:00:00+08:00', next_mode)
    job = finish(environment.uploads, result['id'])
    assert job['status'] == 'success' and job['next_schedule'] is None
    assert environment.writes[1] == ('completed', (SID, {"'RL1'!A8": 'Completed'}))


@pytest.mark.parametrize('remote', [False, True])
def test_upload_endpoint_time_without_mode_does_not_write_next_dates(environment, monkeypatch, remote):
    from api.routers import ot3_pmi as router
    from modules.auth.dependencies import require_platform_access
    monkeypatch.setattr('modules.ot3_pmi.uploads.pmi_uploads', lambda: environment.uploads)
    monkeypatch.setattr('modules.ot3_pmi.uploads.machine_files', lambda *_, **__: csv_bytes())
    app = FastAPI()
    app.include_router(router.router)
    app.dependency_overrides[require_platform_access] = lambda: SimpleNamespace(id='alice')
    client = TestClient(app)
    params = dict(source=SID, sheet_id=1001, stage=STAGES[0], mode=MODES[0],
                  completed_at='2026-12-08T12:00:00+08:00')
    base = '/production/aging-validation/ot3-pmi/uploads'
    if remote:
        response = client.post(base + '/remote', json={**params, 'ip': '192.168.6.244',
                               'path': 'run/data.csv', 'size': 1, 'modified_at': 1})
    else:
        response = client.post(base, data=params, files={'file': ('data.csv', csv_bytes(), 'text/csv')})
    assert response.status_code == 202
    job = finish(environment.uploads, response.json()['id'])
    assert job['status'] == 'success' and job['next_schedule'] is None
    assert environment.writes[1][1][1] == {"'RL1'!A8": 'Completed'}
