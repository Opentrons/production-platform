import json

import httplib2
import pytest
from googleapiclient.errors import HttpError

from core.google import GoogleDriver, GoogleDriverError
from core.google.sheet_upload import SheetWriteState, value_chunks


class Request:
    def __init__(self, execute):
        self.execute = execute


class Sheets:
    def __init__(self):
        self.writes, self.clears, self.resizes = [], [], []
        self.fail_at = None
        self.max_payload = None

    def spreadsheets(self): return self
    def values(self): return self

    def batchUpdate(self, **kwargs):
        def execute():
            body = kwargs['body']
            if 'requests' in body:
                self.resizes.append(body)
                return {}
            if self.max_payload and len(json.dumps(body)) > self.max_payload:
                try:
                    raise TimeoutError('The write operation timed out')
                except TimeoutError as exc:
                    raise GoogleDriverError('Google API write failed') from exc
            if self.fail_at == len(self.writes):
                raise GoogleDriverError('Simulated permanent failure')
            self.writes.append(body)
            return {}
        return Request(execute)

    def update(self, **kwargs):
        return self.batchUpdate(body={'valueInputOption': kwargs['valueInputOption'], 'data': [{
            'range': kwargs['range'], **kwargs['body'],
        }]})

    def batchClear(self, **kwargs):
        return Request(lambda: self.clears.append(kwargs['body']) or {})


def writer():
    driver = GoogleDriver(allow_interactive_auth=False)
    service = Sheets()
    driver._sheets_service = service
    driver._execute = lambda factory: factory().execute()
    driver._execute_retryable = lambda factory, **kwargs: factory().execute()
    return driver, service


def meta(rows=1000, columns=26):
    return [{'title': 'life', 'sheetId': 5, 'gridProperties': {'rowCount': rows, 'columnCount': columns}}]


def test_resume_after_confirmed_chunk_and_clear_only_after_success():
    driver, service = writer()
    values = [['1', '20']] * 30000
    state = SheetWriteState()
    service.fail_at = 1
    with pytest.raises(GoogleDriverError):
        driver.replace_sheet_values('book', 'life', values, metadata=meta(), state=state)
    assert state.confirmed_rows == 800
    assert not state.finished
    assert service.clears == []
    assert len(service.resizes) == 1
    service.fail_at = None
    driver.replace_sheet_values('book', 'life', values, metadata=meta(40000), state=state)
    assert service.writes[0]['data'][0]['range'] == "'life'!A1:B800"
    assert service.writes[1]['data'][0]['range'] == "'life'!A801:B1600"
    assert sum(len(write['data'][0]['values']) for write in service.writes) == len(values)
    assert service.clears == [{'ranges': ["'life'!A30001:Z40000", "'life'!C1:Z30000"]}]
    assert state.finished
    driver.replace_sheet_values('book', 'life', values, metadata=meta(), state=state)
    assert len(service.writes) == 38


def test_raw_numbers_ragged_rows_and_formula_text_are_preserved():
    driver, service = writer()
    driver.replace_sheet_values('book', 'life', [['cycle', 'force', 'id'], ['1', '2.5', '0001'], ['2'], ['=SUM(A1:A3)', 'NaN', 'SN']], metadata=meta(4, 3))
    assert service.writes[0]['valueInputOption'] == 'RAW'
    assert service.writes[0]['data'][0]['values'] == [['cycle', 'force', 'id'], [1, 2.5, '0001'], [2, '', ''], ['=SUM(A1:A3)', 'NaN', 'SN']]
    assert not service.resizes


def test_raw_replacement_releases_columns_before_growing_rows():
    driver, service = writer()
    original_update = service.batchUpdate
    grid = {'rows': 1000, 'columns': 26}
    other_cells = 18731161 - 1000 * 26
    def limited_update(**kwargs):
        request = original_update(**kwargs)
        execute = request.execute
        def enforce_capacity():
            for item in kwargs.get('body', {}).get('requests', []):
                properties = item.get('updateSheetProperties', {}).get('properties', {}).get('gridProperties', {})
                # Reproduce Google's row-expansion validation at the old width.
                if 'rowCount' in properties:
                    assert other_cells + properties['rowCount'] * grid['columns'] <= 20000000
                    grid['rows'] = properties['rowCount']
                if 'columnCount' in properties:
                    grid['columns'] = properties['columnCount']
            return execute()
        return Request(enforce_capacity)
    service.batchUpdate = limited_update
    values = [['1'] * 9] * 117014
    driver.replace_sheet_values('book', 'life', values, metadata=meta(), compact_columns=True)
    shrink, grow = [r['requests'][0]['updateSheetProperties'] for r in service.resizes]
    assert shrink['properties']['gridProperties'] == {'columnCount': 9}
    assert shrink['fields'] == 'gridProperties.columnCount'
    assert grow['properties']['gridProperties'] == {'rowCount': 117014}
    assert grow['fields'] == 'gridProperties.rowCount'
    assert not service.clears, 'No cleared range may refer to removed J:Z columns'
    assert sum(len(w['data'][0]['values']) for w in service.writes) == len(values)
    assert other_cells + grid['rows'] * grid['columns'] == 19758287


def test_compact_columns_preserves_resume_and_only_clears_existing_row_tail():
    driver, service = writer()
    state = SheetWriteState(confirmed_rows=800)
    driver.replace_sheet_values('book', 'life', [['1','2']] * 1000, metadata=meta(1200),
                                state=state, compact_columns=True)
    assert service.writes[0]['data'][0]['range'] == "'life'!A801:B1000"
    assert service.clears == [{'ranges': ["'life'!A1001:B1200"]}]
    assert state.finished


def test_capacity_failure_has_actionable_message_and_never_writes_or_clears():
    driver, service = writer()
    def fail(factory, **kwargs):
        raise GoogleDriverError('此操作会使其超出 20000000 个单元格的限制')
    driver._execute_retryable = fail
    with pytest.raises(GoogleDriverError, match='单元格总量超限.*释放空白网格'):
        driver.replace_sheet_values('book', 'life', [['1']] * 2000, metadata=meta(), compact_columns=True)
    assert not service.writes and not service.clears


def test_capacity_recovery_trims_only_verified_empty_trailing_columns():
    driver, service = writer()
    driver.get_sheet_metadata = lambda *args, **kwargs: meta(58514, 26)
    reads = []
    def get(**kwargs):
        reads.append(kwargs)
        return Request(lambda: {'sheets': [{'properties': {'sheetId':5}, 'data': []}]})
    service.get = get
    assert driver.trim_empty_sheet_columns('book','life',9) == 58514 * 17
    assert reads[0]['ranges'] == ["'life'!J1:Z58514"]
    assert 'effectiveValue' in reads[0]['fields']
    assert service.resizes == [{'requests':[{'updateSheetProperties': {
        'properties': {'sheetId':5,'gridProperties':{'columnCount':9}}, 'fields':'gridProperties.columnCount',
    }}]}]
    assert not service.writes and not service.clears


@pytest.mark.parametrize('cell', [
    {'userEnteredValue':{'formulaValue':'=""'}}, {'userEnteredValue':{'numberValue':0}},
    {'userEnteredValue':{'boolValue':False}}, {'effectiveValue':{'numberValue':0}},
    {'note':'keep'}, {'dataValidation':{'strict':False}},
])
def test_capacity_recovery_preserves_content_even_when_it_displays_blank(cell):
    driver, service = writer()
    driver.get_sheet_metadata = lambda *args, **kwargs: meta()
    service.get = lambda **kwargs: Request(lambda: {'sheets':[{'properties':{'sheetId':5},
        'data':[{'rowData':[{'values':[cell]}]}]}]})
    assert driver.trim_empty_sheet_columns('book','life',9) == 0
    assert not service.resizes


def test_capacity_recovery_preserves_protected_sheet():
    driver, service = writer()
    driver.get_sheet_metadata = lambda *args, **kwargs: meta()
    service.get = lambda **kwargs: Request(lambda: {'sheets':[{'properties':{'sheetId':5},
        'protectedRanges':[{'protectedRangeId':1}]}]})
    assert driver.trim_empty_sheet_columns('book','life',9) == 0
    assert not service.resizes


def test_timeout_reduces_payload_and_continues_at_confirmed_rows():
    driver, service = writer()
    service.max_payload = 80000
    state = SheetWriteState(max_bytes=100000)
    values = [['x' * 100] * 9 for _ in range(250)]
    driver.replace_sheet_values('book', 'life', values, metadata=meta(), state=state)
    assert state.max_bytes == 50000
    assert state.confirmed_rows == 250
    assert sum(len(w['data'][0]['values']) for w in service.writes) == 250


def test_missing_source_is_created_with_full_capacity_without_another_metadata_read():
    driver, service = writer()
    driver.replace_sheet_values('book', 'life', [['1']] * 2001, metadata=[])
    props = service.resizes[0]['requests'][0]['addSheet']['properties']
    assert props['gridProperties'] == {'rowCount': 2001, 'columnCount': 1}
    assert len(service.writes) == 3


def test_chunk_payload_bounds_include_non_ascii_and_padding():
    values = [['测试' * 30, str(i)] if i % 2 else ['1'] for i in range(1000)]
    chunks = list(value_chunks(values, max_bytes=64000))
    assert sum(len(rows) for _, rows in chunks) == len(values)
    assert len(chunks) > 1
    assert all(len(json.dumps(rows).encode()) < 64000 for _, rows in chunks)
    assert all(len(row) == 2 for _, rows in chunks for row in rows)


def test_retry_works_without_backup_proxy_and_rebuilds_transport(monkeypatch):
    from core.google import client
    driver = GoogleDriver(allow_interactive_auth=False)
    monkeypatch.setattr(driver, '_ensure_services', lambda **kwargs: None)
    monkeypatch.setattr(client.google_proxy_manager, 'failover', lambda proxy: None)
    delays = []
    monkeypatch.setattr(client.time, 'sleep', delays.append)
    attempts = []
    def execute():
        attempts.append(1)
        if len(attempts) < 3:
            raise TimeoutError('The write operation timed out')
        return {'ok': True}
    assert driver._execute_retryable(lambda: Request(execute)) == {'ok': True}
    assert len(attempts) == 3
    assert len(delays) == 2


def test_invalid_range_does_not_retry(monkeypatch):
    from core.google import client
    driver = GoogleDriver(allow_interactive_auth=False)
    monkeypatch.setattr(driver, '_ensure_services', lambda **kwargs: None)
    monkeypatch.setattr(client.time, 'sleep', lambda delay: pytest.fail('400 must not be retried'))
    def fail():
        raise HttpError(httplib2.Response({'status': '400'}), b'{"error":{"message":"invalid range"}}')
    with pytest.raises(GoogleDriverError):
        driver._execute_retryable(lambda: Request(fail))


def test_legacy_checkpoint_uses_small_chunks_without_losing_confirmed_rows():
    driver, service = writer()
    state = SheetWriteState(confirmed_rows=1000, max_bytes=1_500_000)
    driver.replace_sheet_values('book', 'life', [['1', '20']] * 2000, metadata=meta(2000), state=state)
    assert state.max_bytes <= 128 * 1024
    assert [w['data'][0]['range'] for w in service.writes] == ["'life'!A1001:B1800", "'life'!A1801:B2000"]


def test_write_timeout_is_split_immediately_not_retried_as_a_large_request(monkeypatch):
    from core.google import client
    driver = GoogleDriver(allow_interactive_auth=False)
    monkeypatch.setattr(driver, '_ensure_services', lambda **kwargs: None)
    monkeypatch.setattr(client.time, 'sleep', lambda delay: pytest.fail('Split immediately'))
    monkeypatch.setattr(client.google_proxy_manager, 'failover', lambda proxy: pytest.fail('No failover on first timeout'))
    count = []
    def fail():
        count.append(1)
        raise TimeoutError('The write operation timed out')
    with pytest.raises(GoogleDriverError):
        driver._execute_retryable(lambda: Request(fail), split_on_timeout=True)
    assert len(count) == 1


def test_retry_is_single_layer_even_with_a_backup_proxy(monkeypatch):
    from core.google import client
    driver = GoogleDriver(allow_interactive_auth=False)
    monkeypatch.setattr(driver, '_ensure_services', lambda **kwargs: None)
    monkeypatch.setattr(client.time, 'sleep', lambda delay: None)
    failovers, requests = [], []
    monkeypatch.setattr(client.google_proxy_manager, 'failover', lambda proxy: failovers.append(proxy) or 'backup')
    def fail():
        requests.append(1)
        raise ConnectionError('connection reset')
    with pytest.raises(GoogleDriverError):
        driver._execute_retryable(lambda: Request(fail), attempts=2)
    assert len(requests) == 2
    assert len(failovers) == 1


def test_quota_error_waits_without_shrinking_or_replacing_connection(monkeypatch):
    from core.google import client
    driver = GoogleDriver(allow_interactive_auth=False)
    monkeypatch.setattr(driver, '_ensure_services', lambda **kwargs: None)
    monkeypatch.setattr(driver, '_discard_services', lambda: pytest.fail('429 must keep transport'))
    delays, attempts = [], []
    monkeypatch.setattr(client.time, 'sleep', delays.append)
    def execute():
        attempts.append(1)
        if len(attempts) == 1:
            raise HttpError(httplib2.Response({'status': '429', 'retry-after': '20'}), b'{"error":{"message":"quota"}}')
        return {}
    driver._execute_retryable(lambda: Request(execute), split_on_timeout=True)
    assert delays == [20]
    assert len(attempts) == 2


def test_upload_pins_proxy_and_reuses_credentials_and_services(monkeypatch):
    from types import SimpleNamespace
    from core.google import client
    driver = GoogleDriver(allow_interactive_auth=False)
    current = [('first', 1)]
    created, loaded = [], []
    monkeypatch.setattr(client.google_proxy_manager, 'current', lambda: current[0])
    monkeypatch.setattr(driver, '_load_credentials', lambda proxy: loaded.append(proxy) or SimpleNamespace(valid=True))
    monkeypatch.setattr(client, 'build_google_service', lambda name, version, creds, proxy_url: created.append((name, proxy_url)) or object())
    with driver.upload_session():
        first = driver._sheets_service
        current[0] = ('second', 2)
        driver._ensure_services()
        assert driver._sheets_service is first
        assert driver._proxy_url == 'first'
    with driver.upload_session():
        assert driver._proxy_url == 'second'
        assert len(loaded) == 1
        second = driver._sheets_service
    with driver.upload_session():
        assert driver._sheets_service is second
    assert len(created) == 4


def test_fixed_proxy_is_not_replaced_by_manager_or_environment(monkeypatch):
    from types import SimpleNamespace
    from core.google import client
    driver = GoogleDriver(allow_interactive_auth=False, proxy_url='http://fixed-proxy')
    monkeypatch.setattr(client.google_proxy_manager, 'current', lambda: ('http://other-proxy', 3))
    monkeypatch.setattr(driver, '_load_credentials', lambda proxy: SimpleNamespace(valid=True))
    sessions = []
    def build(*args, proxy_url):
        assert proxy_url == 'http://fixed-proxy'
        session = SimpleNamespace(trust_env=True, _auth_request=SimpleNamespace(session=SimpleNamespace(trust_env=True)))
        sessions.append(session)
        return SimpleNamespace(_http=SimpleNamespace(session=session))
    monkeypatch.setattr(client, 'build_google_service', build)
    with driver.upload_session():
        assert driver._proxy_url == 'http://fixed-proxy'
        assert all(not session.trust_env and not session._auth_request.session.trust_env for session in sessions)
