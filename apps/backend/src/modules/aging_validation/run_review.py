from __future__ import annotations

import csv
import hashlib
import io
import json
import time
from pathlib import PurePosixPath

from modules.aging_validation.live_progress import SAMPLE_TTL, live_monitor
from modules.gripper_pmi_lifetime import TEST_PROGRESS, progress_plan


def known_result(source):
    from modules.aging_validation.automation import automation
    from modules.aging_validation.ot3_files import OT3_DATA_ROOT

    full_path = str(OT3_DATA_ROOT / source['relative'])
    with automation().db() as db:
        row = db.execute("""SELECT data FROM tasks WHERE ip=? AND json_extract(data,'$.remote_path')=?
            AND json_extract(data,'$.remote_sha256') IS NOT NULL ORDER BY rowid DESC LIMIT 1""",
                         (source['ip'], full_path)).fetchone()
    if not row:
        return None
    return json.loads(row['data'])


def still_running(params, source):
    for device in live_monitor().store.public()['devices']:
        if (device['ip'] != source['ip'] or device['status'] not in {'running', 'waiting'}
                or not device['sampled_at'] or time.time() - device['sampled_at'] > SAMPLE_TTL):
            continue
        if (any(PurePosixPath(source['relative']).name in line for line in device.get('recent_logs', []))
                or (device['gripper_sn'] == params['serial_number'] and device['phase'] == params['progress'])):
            return True
    return False


def run_expectations(params):
    progress = params['progress'].strip()
    if progress not in TEST_PROGRESS:
        raise ValueError('不支持的测试进度。')
    earlier = list(TEST_PROGRESS)[:list(TEST_PROGRESS).index(progress)]
    return {progress_plan(progress, stage)['current_run_cycles'] for stage in ['', *earlier]}


def review_life(params, source):
    if not source:
        return {'completion': 'unverified'}
    result = known_result(source)
    if result:
        config = result['config']
        if (config['sn'], config['phase'], result['size']) != (
            params['serial_number'].strip(), params['progress'].strip(), source['size'],
        ):
            return {'completion': 'invalid'}
        return {'completion': 'verified', 'cycles': result['config']['cycles']}
    if still_running(params, source):
        return {'completion': 'running'}
    from modules.aging_validation.ot3_files import LifetimeOt3Files
    tail = LifetimeOt3Files(source['ip']).read_tail(source['relative'], source['size'], source['modified_at'])
    cycles = None
    for row in csv.reader(io.StringIO(tail)):
        if len(row) == 9 and row[1].isascii() and row[1].isdigit() and row[2] == params['serial_number'].strip():
            cycles = int(row[1])
    if cycles is not None and cycles not in run_expectations(params):
        return {'completion': 'invalid', 'cycles': cycles}
    return {'completion': 'unverified', 'cycles': cycles}


def validate_manual_life(params, content, ot3_source, allow_unverified):
    if ot3_source:
        result = known_result(ot3_source)
        if result:
            config = result['config']
            if (config['sn'], config['phase']) != (params['serial_number'].strip(), params['progress'].strip()):
                raise ValueError('自动任务结果的 SN 或阶段与上传配置不匹配。')
            if hashlib.sha256(content).hexdigest() != result['remote_sha256']:
                raise ValueError('文件与本轮结果校验值不一致。')
            return
        if still_running(params, ot3_source):
            raise ValueError('该 OT3 寿命测试仍在运行，请测试结束后重新扫描。')
    if not allow_unverified:
        raise ValueError('本轮完成状态无法确认，请重新预览并确认旧文件。')
    try:
        rows = csv.reader(io.StringIO(content.decode('utf-8-sig')), strict=True)
        header = next((row for _, row in zip(range(40), rows)
                       if {'cycle', 'gripper'} <= {cell.strip().casefold() for cell in row}), None)
        if not header:
            return
        columns = [cell.strip().casefold() for cell in header]
        cycle_col, sn_col = columns.index('cycle'), columns.index('gripper')
        last = 0
        for row in rows:
            if not row:
                continue
            if len(row) != len(header) or row[sn_col].strip() != params['serial_number'].strip():
                raise ValueError('CSV 数据列或 Gripper SN 与本轮配置不匹配。')
            try:
                cycle = int(row[cycle_col])
            except ValueError as exc:
                raise ValueError('CSV 的循环编号无法识别。') from exc
            if cycle < 1 or cycle not in {last, last + 1}:
                raise ValueError('CSV 的循环编号不连续，可能是未完成的数据。')
            last = cycle
        if last not in run_expectations(params):
            raise ValueError(f'CSV 循环次数 ({last:,}) 与该阶段的计划不匹配。')
    except (UnicodeError, csv.Error) as exc:
        raise ValueError('CSV 格式无法校验。') from exc
