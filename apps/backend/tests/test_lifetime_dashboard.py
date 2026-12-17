from types import SimpleNamespace

import pytest

from modules.aging_validation.dashboard import LifetimeDashboard, parse_device
from modules.aging_validation.dashboard_cache import DashboardCache


HEADERS = ['Status', 'Lifetime', 'SN', 'Mode', 'Total Cycles', 'Test Duration (min)',
           'Hours²', 'Days', 'Avg Jaw Disp (mm)', 'Max Jaw Disp (mm)', 'Total Stalls', 'Start Date', 'End Date']


def report(sn='CUSTOM123'):
    return [[], ['Unrelated title'], HEADERS,
            ['Completed', '1/8 Lifetime', sn, 'Fast', '19,500', '5889.6', '', '', '4.9', '5.1', '0'],
            ['In Progress', '1/4 Lifetime', sn, 'Fast', '', '', '', '', '', '', '', '2026-12-01 10:00'],
            ['Pending', '1/2 Lifetime', sn], [],
            ['Gripper', 'Avg Force (N)', 'Lifetime 进度 / Lifetime Progress'],
            [sn, '21.4', '1/8 Lifetime']]


def test_header_detection_and_pmi_do_not_double_count():
    d = parse_device({'title': 'Report Alpha', 'sheetId': 77}, report(), 'abc')
    assert d['sn'] == 'CUSTOM123'
    assert d['stage_count'] == 3
    assert d['completed_stages'] == 1
    assert d['cycles'] == 19500
    assert d['hours'] == 98.16
    assert d['stalls'] == 0
    assert d['status'] == 'running'
    assert d['pmi'][0]['force'] == 21.4
    assert d['stages'][1]['planned_cycles'] == 19500
    assert d['stages'][1]['estimated_end'].startswith('2026-12-05T12:09:36')
    assert parse_device({'title': 'Gripper_报告模版', 'sheetId': 1}, report(), 'abc') is None
    assert parse_device({'title': 'raw', 'sheetId': 2}, [['Cycle', 'Jaw displacement'], ['1', '4.9']], 'abc') is None


def test_missing_values_not_reported_as_zero_and_formula_warnings():
    rows = [HEADERS, ['In Progress', '1/8 Lifetime', 'ABC', 'Fast', '#REF!']]
    d = parse_device({'title': 'ABC', 'sheetId': 9}, rows, 'abc')
    assert d['cycles'] is None
    assert d['stalls'] is None
    assert d['cycle_percent'] is None
    assert d['warnings']


class FakeDriver:
    calls = 0
    def get_file_metadata(self, _):
        self.calls += 1
        return SimpleNamespace(name='Test report', modified_time='2026-12-01T00:00:00Z')
    def get_sheet_metadata(self, _):
        return [{'title': 'A', 'sheetId': 77}, {'title': 'B', 'sheetId': 88}]
    def _quote_sheet_title(self, title):
        return f"'{title}'"
    def read_spreadsheet_ranges(self, _, ranges):
        assert ranges == ["'A'!A1:Q200", "'B'!A1:Q200"]
        return [report('SN1'), report('SN2')]


def test_dynamic_fleet_cache_and_refresh(tmp_path):
    driver = FakeDriver()
    dashboard = LifetimeDashboard(driver, cache=DashboardCache(tmp_path / 'cache.sqlite3'))
    result = dashboard.load('https://docs.google.com/spreadsheets/d/abcdefghijklmnopqrstuv/edit?gid=88')
    assert result['summary']['devices'] == 2
    assert result['summary']['cycles'] == 39000
    assert result['summary']['running'] == 2
    assert dashboard.load('abcdefghijklmnopqrstuv')['cached']
    assert driver.calls == 1
    dashboard.load('abcdefghijklmnopqrstuv', True)
    assert driver.calls == 2
    with pytest.raises(ValueError):
        dashboard.load('https://example.org/spreadsheets/d/abcdefghijklmnopqrstuv/edit')


def test_google_report_ranges_batched_without_reading_raw_sheets():
    from core.google import GoogleDriver
    calls = []
    class Request:
        def __init__(self, payload): self.payload = payload
        def execute(self): return self.payload
    class Service:
        def spreadsheets(self): return self
        def values(self): return self
        def batchGet(self, **kwargs):
            calls.append(kwargs)
            return Request({'valueRanges': [{'values': [[r]]} for r in kwargs['ranges']]})
    driver = GoogleDriver(allow_interactive_auth=False)
    driver._sheets_service = Service()
    driver._execute = lambda factory: factory().execute()
    ranges = [f"'Report {i}'!A1:Q200" for i in range(97)]
    result = driver.read_spreadsheet_ranges('test', ranges)
    assert [len(c['ranges']) for c in calls] == [50, 47]
    assert [r[0][0] for r in result] == ranges


def test_dashboard_route_returns_structured_error(monkeypatch):
    import asyncio
    from fastapi import HTTPException
    from api.routers import gripper_pmi_lifetime as routes
    def fail(*args):
        raise RuntimeError('Connection timed out')
    monkeypatch.setattr(routes.dashboard, 'load', fail)
    with pytest.raises(HTTPException) as error:
        asyncio.run(routes.get_lifetime_dashboard(source='abcdefghijklmnopqrstuv', refresh=False))
    assert error.value.status_code == 502
    assert 'Connection timed out' in error.value.detail


def test_persistent_cache_survives_new_dashboard_and_ttl_expiry(tmp_path):
    clock = [1000.0]
    path = tmp_path / 'cache.sqlite3'
    cache = DashboardCache(path, ttl=600, clock=lambda: clock[0])
    driver = FakeDriver()
    dashboard = LifetimeDashboard(driver, cache=cache)
    source = 'abcdefghijklmnopqrstuv'
    dashboard.load(source)
    clock[0] += 500
    restarted = LifetimeDashboard(driver, cache=DashboardCache(path, ttl=600, clock=lambda: clock[0]))
    assert restarted.load(source)['cached']
    assert driver.calls == 1
    clock[0] += 101
    assert not restarted.load(source)['cached']
    assert driver.calls == 2
    restarted.load(source, True)
    assert driver.calls == 3


def test_refresh_failure_keeps_snapshot_and_avoids_repeated_failed_google_calls(tmp_path):
    clock = [1000.0]
    cache = DashboardCache(tmp_path / 'cache.sqlite3', clock=lambda: clock[0])
    driver = FakeDriver()
    dashboard = LifetimeDashboard(driver, cache)
    source = 'abcdefghijklmnopqrstuv'
    initial = dashboard.load(source)
    def fail(_):
        driver.calls += 1
        raise TimeoutError('connection timed out')
    driver.get_file_metadata = fail
    fallback = dashboard.load(source, True)
    assert fallback['cached'] and fallback['stale']
    assert fallback['devices'] == initial['devices']
    assert fallback['cache_error'] == 'TimeoutError'
    assert dashboard.load(source)['cached']
    assert driver.calls == 2
    clock[0] += 61
    dashboard.load(source)
    assert driver.calls == 3


def test_refresh_lease_coalesces_across_dashboard_instances(tmp_path):
    path = tmp_path / 'cache.sqlite3'
    cache = DashboardCache(path)
    driver = FakeDriver()
    dashboard = LifetimeDashboard(driver, cache)
    source = 'abcdefghijklmnopqrstuv'
    dashboard.load(source)
    reservation = cache.claim(source)
    other = LifetimeDashboard(driver, DashboardCache(path))
    result = other.load(source, True)
    assert result['cached'] and result['cache']['refreshing']
    assert driver.calls == 1
    cache.fail(source, reservation, 'interrupted')


def test_invalidation_during_refresh_does_not_mark_old_snapshot_fresh(tmp_path):
    cache = DashboardCache(tmp_path / 'cache.sqlite3')
    source = 'abcdefghijklmnopqrstuv'
    first = cache.claim(source)
    cache.invalidate(source)
    saved = cache.save(source, first, {'devices': []})
    assert not saved['fresh']
    assert cache.response(saved)['cache']['invalidated']
    next_refresh = cache.claim(source)
    assert cache.save(source, next_refresh, {'devices': []})['fresh']


def test_upload_invalidation_forces_one_new_read_only_for_that_source(tmp_path):
    cache = DashboardCache(tmp_path / 'cache.sqlite3')
    driver = FakeDriver()
    dashboard = LifetimeDashboard(driver, cache)
    source = 'abcdefghijklmnopqrstuv'
    dashboard.load(source)
    cache.invalidate('another-google-sheet')
    assert dashboard.load(source)['cached']
    cache.invalidate(source)
    assert not dashboard.load(source)['cached']
    assert driver.calls == 2
    assert dashboard.load(source)['cached']
