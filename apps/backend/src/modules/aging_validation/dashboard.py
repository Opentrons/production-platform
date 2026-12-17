from __future__ import annotations

import math
import re
import threading
from datetime import datetime, timedelta
from fractions import Fraction
from urllib.parse import urlparse
from zoneinfo import ZoneInfo

from core.google import GoogleDriver
from modules.aging_validation.dashboard_cache import dashboard_cache
from modules.gripper_pmi_lifetime import BASE_CYCLES, duration_days

# Header aliases describe the report schema, rather than device names or row numbers.
ALIASES = {
    'status': ['status', '状态', '测试状态'],
    'stage': ['lifetime', 'lifetime progress', '测试进度', '阶段', '寿命进度', 'lifetime 进度'],
    'sn': ['sn', 'serial number', '设备sn', '设备 sn', 'gripper'],
    'mode': ['mode', '测试模式'],
    'cycles': ['total cycles', 'cycles', '累计 cycles', '累计次数'],
    'minutes': ['test duration (min)', 'duration (min)'],
    'hours': ['hours²', 'hours', 'duration (hours)', '测试时长(h)'],
    'days': ['days', '天数'],
    'jaw_avg': ['avg jaw disp (mm)', 'avg jaw disp', '平均爪位移'],
    'jaw_max': ['max jaw disp (mm)', '最大爪位移'],
    'stalls': ['total stalls', 'stalls', '累计 stalls'],
    'start': ['start date', '开始时间'],
    'end': ['end date', '预计结束时间', '结束时间'],
    'input_force': ['input force (n)'],
    'force': ['avg force (n)'],
    's0_air': ['avg cap (air) [s0] (pf)'],
    's0_slot': ['avg cap (slot) [s0] (pf)'],
    's1_air': ['avg cap (air) [s1] (pf)'],
    's1_slot': ['avg cap (slot) [s1] (pf)'],
}
NUMBERS = {'cycles', 'minutes', 'hours', 'days', 'jaw_avg', 'jaw_max', 'stalls',
           'input_force', 'force', 's0_air', 's0_slot', 's1_air', 's1_slot'}


def normalize(value):
    return re.sub(r'\s+', ' ', str(value or '').strip()).casefold()


def header_map(row):
    result = {}
    for i, cell in enumerate(row):
        parts = [normalize(cell)] + [normalize(p) for p in str(cell).split(' / ')]
        for key, aliases in ALIASES.items():
            if any(p in aliases for p in parts):
                result[key] = i
    return result


def number(value):
    try:
        parsed = float(str(value).replace(',', '').strip())
        return parsed if math.isfinite(parsed) else None
    except (ValueError, TypeError):
        return None


def stage_fraction(value):
    match = re.fullmatch(r'\s*(\d+(?:/\d+)?)\s*(?:lifetime|寿命)\s*', str(value), re.I)
    try:
        return float(Fraction(match[1])) if match else None
    except (ValueError, ZeroDivisionError):
        return None


def status_key(value):
    text = normalize(value)
    if text.startswith(('completed', '已完成')):
        return 'completed'
    if text.startswith(('in progress', '进行中', '运行中')):
        return 'running'
    if text.startswith(('pending', '待测试', '未开始')):
        return 'pending'
    if text.startswith(('failed', 'error', '失败', '异常')):
        return 'failed'
    return 'unknown'


def parse_datetime(value):
    try:
        dt = datetime.fromisoformat(str(value).replace('Z', '+00:00'))
        return dt.replace(tzinfo=ZoneInfo('Asia/Shanghai')) if dt.tzinfo is None else dt
    except ValueError:
        return None


def parse_device(metadata, rows, spreadsheet_id):
    title = metadata['title']
    if re.search(r'template|模[板版]', title, re.I):
        return None
    header_index = None
    for i, row in enumerate(rows):
        mapping = header_map(row)
        if {'status', 'stage', 'sn'} <= mapping.keys():
            header_index = i
            break
    if header_index is None:
        return None
    stages = []
    warnings = []
    for row_number, row in enumerate(rows[header_index + 1:], header_index + 2):
        def get(key):
            idx = mapping.get(key)
            return str(row[idx]).strip() if idx is not None and idx < len(row) else ''
        name = get('stage')
        fraction = stage_fraction(name)
        if fraction is None:
            # End the stage table at the following section header.
            if stages and 'stage' in header_map(row):
                break
            continue
        if not get('sn'):
            continue
        entry = {key: number(get(key)) if key in NUMBERS else get(key) for key in mapping}
        entry.update(stage=name, fraction=fraction, row=row_number, status_key=status_key(get('status')))
        for key in NUMBERS:
            entry.setdefault(key, None)
        for key in ('start', 'end', 'mode'):
            entry.setdefault(key, '')
        if any(get(key).startswith('#') for key in mapping):
            warnings.append(f'{name}: Google Sheets formula error')
        if entry['hours'] is None and entry['minutes'] is not None:
            entry['hours'] = entry['minutes'] / 60
        if entry['hours'] is None and entry['days'] is not None:
            entry['hours'] = entry['days'] * 24
        stages.append(entry)
    if not stages:
        return None
    sns = list(dict.fromkeys(s['sn'] for s in stages))
    if len(sns) != 1:
        return None
    stages.sort(key=lambda s: s['fraction'])
    previous = 0
    for entry in stages:
        delta = max(0, entry['fraction'] - previous)
        entry['planned_cycles'] = round(delta * 8 * BASE_CYCLES)
        entry['planned_days'] = duration_days(entry['planned_cycles'])
        start = parse_datetime(entry['start'])
        entry['estimated_end'] = (start + timedelta(days=entry['planned_days'])).isoformat() if start else None
        previous = entry['fraction']
    # PMI section is independently detected; never treat it as more lifetime runs.
    pmi = []
    for i, row in enumerate(rows):
        fields = header_map(row)
        if not {'force', 'stage'} <= fields.keys():
            continue
        for cells in rows[i + 1:]:
            record = {k: (str(cells[n]).strip() if n < len(cells) else '') for k, n in fields.items()}
            if stage_fraction(record.get('stage', '')) is None:
                continue
            for key in NUMBERS & record.keys():
                record[key] = number(record[key])
            pmi.append(record)
        break
    completed = [s for s in stages if s['status_key'] == 'completed']
    running = next((s for s in stages if s['status_key'] == 'running'), None)
    current = running or next((s for s in stages if s['status_key'] != 'completed'), stages[-1])
    latest = next((s for s in reversed(stages) if s['cycles'] is not None), None)
    def total(key):
        values = [s[key] for s in stages if s[key] is not None]
        return round(sum(values), 3) if values else None
    actual_cycles = total('cycles')
    expected_cycles = sum(s['planned_cycles'] for s in stages)
    return {
        'sn': sns[0], 'title': title, 'sheet_id': metadata['sheetId'],
        'url': f'https://docs.google.com/spreadsheets/d/{spreadsheet_id}/edit#gid={metadata["sheetId"]}',
        'stages': stages, 'pmi': pmi, 'warnings': warnings,
        'completed_stages': len(completed), 'stage_count': len(stages),
        'stage_percent': round(len(completed) / len(stages) * 100, 1),
        'cycle_percent': round(actual_cycles / expected_cycles * 100, 1) if actual_cycles is not None and expected_cycles else None,
        'cycles': actual_cycles, 'hours': total('hours'), 'stalls': total('stalls'),
        'status': 'failed' if any(s['status_key'] == 'failed' for s in stages) else ('completed' if len(completed) == len(stages) else current['status_key']),
        'current_stage': current['stage'], 'mode': current['mode'],
        'jaw_avg': latest['jaw_avg'] if latest else None,
        'jaw_max': max((s['jaw_max'] for s in stages if s['jaw_max'] is not None), default=None),
    }


class LifetimeDashboard:
    def __init__(self, driver=None, cache=None):
        self.driver = driver or GoogleDriver(allow_interactive_auth=False)
        self.cache = cache if cache is not None else dashboard_cache()
        self._lock = threading.Lock()

    def load(self, source, refresh=False):
        source = source.strip()
        if re.fullmatch(r'[A-Za-z0-9_-]{20,}', source):
            spreadsheet_id = source
        else:
            parsed = urlparse(source)
            match = re.fullmatch(r'/spreadsheets/d/([A-Za-z0-9_-]+)(?:/.*)?', parsed.path)
            if parsed.scheme != 'https' or parsed.hostname != 'docs.google.com' or not match:
                raise ValueError('请输入 Google Sheets 链接或表格 ID')
            spreadsheet_id = match[1]
        previous = self.cache.read(spreadsheet_id)
        if previous and previous['fresh'] and not refresh:
            return self.cache.response(previous)
        if previous and previous['data'] and previous['lease_until'] > self.cache.clock():
            return self.cache.response(previous, refreshing=True)
        with self._lock:
            cached = self.cache.read(spreadsheet_id)
            if cached and cached['fresh'] and (not refresh or cached['revision'] != (previous['revision'] if previous else 0)):
                return self.cache.response(cached)
            if cached and cached['data'] and not refresh and cached['retry_after'] > self.cache.clock():
                return self.cache.response(cached)
            reservation = self.cache.claim(spreadsheet_id)
            if reservation is None:
                if cached and cached['data']:
                    return self.cache.response(cached, refreshing=True)
                raise RuntimeError('设备报告正在同步中，请稍后重试。')
            try:
                result = self._fetch(spreadsheet_id)
                saved = self.cache.save(spreadsheet_id, reservation, result)
                return self.cache.response(saved, cached=False)
            except Exception as exc:
                self.cache.fail(spreadsheet_id, reservation, type(exc).__name__)
                fallback = self.cache.read(spreadsheet_id)
                if fallback and fallback['data']:
                    return self.cache.response(fallback)
                raise

    def _fetch(self, spreadsheet_id):
        file = self.driver.get_file_metadata(spreadsheet_id)
        metadata = [s for s in self.driver.get_sheet_metadata(spreadsheet_id) if s.get('sheetType', 'GRID') == 'GRID']
        if len(metadata) > 500:
            raise ValueError('该表格超过 500 个工作表，请拆分后加载')
        # Discover by headers, not a fixed list of SNs. Only bounded report previews are read.
        ranges = [f"{self.driver._quote_sheet_title(s['title'])}!A1:Q200" for s in metadata]
        values = self.driver.read_spreadsheet_ranges(spreadsheet_id, ranges)
        if len(values) != len(metadata):
            raise ValueError('Google Sheets 返回的工作表数量不完整，请刷新重试')
        devices = [d for s, rows in zip(metadata, values) if (d := parse_device(s, rows, spreadsheet_id))]
        if not devices:
            raise ValueError('未识别到设备报告。需要包含 Status、Lifetime、SN 表头；支持中英文同义表头，扫描前 200 行、A:Q 列。')
        def fleet_sum(key):
            vals = [d[key] for d in devices if d[key] is not None]
            return round(sum(vals), 3) if vals else None
        result = {
            'spreadsheet_id': spreadsheet_id, 'title': file.name,
            'url': f'https://docs.google.com/spreadsheets/d/{spreadsheet_id}/edit',
            'modified_at': file.modified_time,
            'fetched_at': datetime.now(ZoneInfo('Asia/Shanghai')).isoformat(),
            'cached': False, 'devices': devices,
            'summary': {'devices': len(devices), 'completed': sum(d['status'] == 'completed' for d in devices),
                        'running': sum(d['status'] == 'running' for d in devices),
                        'cycles': fleet_sum('cycles'), 'hours': fleet_sum('hours'), 'stalls': fleet_sum('stalls')},
            'warnings': [f'{d["sn"]}: {w}' for d in devices for w in d['warnings']],
        }
        for key in ('cycles', 'hours', 'stalls'):
            if any(d[key] is None for d in devices):
                result['warnings'].append(f'{key}: missing values; total includes available data only')
        return result
