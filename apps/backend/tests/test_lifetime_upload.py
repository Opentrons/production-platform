import asyncio

import pytest

from modules.gripper_pmi_lifetime import GripperPmiLifetimeError, schedule_after_completed_run, upload_config


class RecordingDriver:
    def __init__(self):
        self.sources = []
        self.updates = []

    def get_sheet_metadata(self, spreadsheet_id, **kwargs):
        return [{'title': 'GRPV1220240529004'}]

    def replace_sheet_values(self, spreadsheet_id, source, rows, **kwargs):
        assert kwargs['compact_columns'] is True
        self.sources.append((source, rows))

    def update_spreadsheet_values(self, spreadsheet_id, updates, **kwargs):
        self.updates.append(updates)


def upload(driver, **changes):
    args = dict(driver=driver, serial_number='GRPV1220240529004', test_type='life',
                progress='1/4 Lifetime', mode='Fast', next_start_at='2026-12-01T10:00',
                filename='life.csv', content=b'cycle,force\n1,20\n')
    args.update(changes)
    return upload_config(**args)


def test_life_updates_stage_and_entered_time_without_touching_formula_columns():
    driver = RecordingDriver()
    result = upload(driver)
    assert driver.sources[0][0] == '1/4-life-GRPV1220240529004'
    assert driver.updates == [{
        "'GRPV1220240529004'!A9": 'Completed', "'GRPV1220240529004'!B9": '1/4 Lifetime',
        "'GRPV1220240529004'!D9": 'Fast', "'GRPV1220240529004'!A10": 'In Progress',
        "'GRPV1220240529004'!L10": '2026-12-01 10:00',
        "'GRPV1220240529004'!M10": '2026-12-09 14:19:12',
    }]
    assert result['current_run_cycles'] == 19500
    assert result['next_run_cycles'] == 39000
    assert result['next_duration_days'] == 8.18
    assert result['next_end_at'] == '2026-12-09 14:19:12'


@pytest.mark.parametrize(('progress', 'start', 'row', 'expected'), [
    ('1/8 Lifetime', '2026-12-29T23:00', 9, '2027-01-03 01:09:36'),
    ('1/2 Lifetime', '2026-12-01T02:00Z', 11, '2026-12-17 18:38:24'),
])
def test_next_end_uses_stage_cycles_and_beijing_start_time(progress, start, row, expected):
    driver = RecordingDriver()
    result = upload(driver, progress=progress, next_start_at=start)
    assert result['next_end_at'] == expected
    assert driver.updates[0][f"'GRPV1220240529004'!M{row}"] == expected


@pytest.mark.parametrize('kind', ['cap', 'force'])
def test_measurements_do_not_advance_stage_or_require_time(kind):
    driver = RecordingDriver()
    result = upload(driver, test_type=kind, next_start_at='2026-12-01T10:00')
    assert result['next_end_at'] is None
    assert driver.sources[0][0] == f'1/4-{kind}-GRPV1220240529004'
    assert not any(driver.updates)


def test_missing_next_time_fails_before_any_google_write_and_final_stage_needs_none():
    driver = RecordingDriver()
    with pytest.raises(GripperPmiLifetimeError):
        upload(driver, next_start_at='')
    with pytest.raises(GripperPmiLifetimeError):
        upload(driver, next_start_at='9999-12-31T23:59')
    assert driver.sources == []
    result = upload(driver, progress='3 Lifetime', next_start_at='')
    assert result['next_progress'] is None
    assert result['next_end_at'] is None
    assert all('!L' not in address and '!M' not in address for address in driver.updates[0])


def test_upload_config_uses_server_target():
    from api.routers.gripper_pmi_lifetime import get_upload_config
    from core.config import GOOGLE_GRIPPER_PMI_SPREADSHEET_ID
    config = asyncio.run(get_upload_config())
    assert config['spreadsheet_id'] == GOOGLE_GRIPPER_PMI_SPREADSHEET_ID
    assert config['url'] == f'https://docs.google.com/spreadsheets/d/{GOOGLE_GRIPPER_PMI_SPREADSHEET_ID}/edit'


@pytest.mark.parametrize('freed', [0, 1000000])
def test_capacity_recovery_skips_reports_and_retries_only_after_freeing_cells(freed):
    from core.google import GoogleDriverError
    class CapacityDriver(RecordingDriver):
        attempts = 0
        def __init__(self):
            super().__init__(); self.trimmed = []
        def get_sheet_metadata(self, *args, **kwargs):
            return super().get_sheet_metadata(*args, **kwargs) + [
                {'title':'1/8-life-GRP123','gridProperties':{'rowCount':58514,'columnCount':26}},
                {'title':'report','gridProperties':{'rowCount':58514,'columnCount':26}},
                {'title':'1/4-cap-GRP123','gridProperties':{'rowCount':58514,'columnCount':26}},
            ]
        def replace_sheet_values(self, *args, **kwargs):
            self.attempts += 1
            if self.attempts == 1: raise GoogleDriverError('单元格总量超限')
            super().replace_sheet_values(*args, **kwargs)
        def trim_empty_sheet_columns(self, sid, title, columns):
            self.trimmed.append((title,columns)); return freed
    driver = CapacityDriver()
    if freed:
        assert upload(driver)['rows_written'] == 2
        assert driver.attempts == 2 and driver.updates
    else:
        with pytest.raises(GoogleDriverError, match='单元格总量超限'): upload(driver)
        assert driver.attempts == 1 and not driver.updates
    assert driver.trimmed == [('1/8-life-GRP123',9)]


def test_automatic_upload_marks_only_current_stage():
    driver=RecordingDriver()
    result=upload(driver,next_start_at='',advance_next_stage=False,completed_stage='')
    assert result['next_start_at'] is None
    assert result['next_end_at'] is None
    assert result['current_run_cycles'] == 39000
    assert result['current_duration_days'] == 8.18
    assert driver.updates==[{"'GRPV1220240529004'!A9":'Completed',"'GRPV1220240529004'!B9":'1/4 Lifetime',"'GRPV1220240529004'!D9":'Fast'}]


def test_schedule_after_auto_upload_only_writes_dates_for_pending_stage():
    driver = RecordingDriver()
    sn = 'GRPV1220240529004'
    driver.read_spreadsheet_values = lambda *_: [['Completed', '1/4 Lifetime'], ['Pending', '1/2 Lifetime']]
    result = schedule_after_completed_run(driver, sn, '1/4 Lifetime', '2026-12-01T10:00')
    assert result['next_run_cycles'] == 39000
    assert driver.updates == [{f"'{sn}'!L10": '2026-12-01 10:00', f"'{sn}'!M10": '2026-12-09 14:19:12'}]
    driver.read_spreadsheet_values = lambda *_: [['Completed', '1/4 Lifetime'], ['In Progress', '1/2 Lifetime']]
    with pytest.raises(GripperPmiLifetimeError, match='不能覆盖排期'):
        schedule_after_completed_run(driver, sn, '1/4 Lifetime', '2026-12-01T11:00')
    assert len(driver.updates) == 1


def test_manual_lifetime_validation_rejects_partial_or_wrong_device_csv():
    from modules.aging_validation.run_review import validate_manual_life
    params = {'serial_number': 'GRP123', 'progress': '1/8 Lifetime'}
    header = b'Robot Name,Machine\nTime,Cycle,Gripper,State\n'
    with pytest.raises(ValueError, match='计划不匹配'):
        validate_manual_life(params, header + b'0,1,GRP123,Drop\n', None, True)
    with pytest.raises(ValueError, match='Gripper SN'):
        validate_manual_life(params, header + b'0,1,WRONG,Drop\n', None, True)
    with pytest.raises(ValueError, match='完成状态无法确认'):
        validate_manual_life(params, b'cycle,force\n1,20\n', None, False)


def test_life_review_blocks_running_and_checks_managed_result(monkeypatch):
    from modules.aging_validation import run_review
    params = {'serial_number': 'GRP123', 'progress': '1/8 Lifetime'}
    source = {'ip': '192.168.6.66', 'relative': 'run/data.csv', 'size': 8}
    monkeypatch.setattr(run_review, 'known_result', lambda source: None)
    monkeypatch.setattr(run_review, 'still_running', lambda *args: True)
    assert run_review.review_life(params, source) == {'completion': 'running'}
    result = {'size': 8, 'config': {'sn': 'GRP123', 'phase': '1/8 Lifetime', 'cycles': 19500}}
    monkeypatch.setattr(run_review, 'known_result', lambda source: result)
    assert run_review.review_life(params, source) == {'completion': 'verified', 'cycles': 19500}
    assert run_review.review_life(params, {**source, 'size': 9}) == {'completion': 'invalid'}
