"""Read-only monitoring for PEEK burn-in blocks and current checks."""
import re
from uuid import uuid4

from modules.aging_workspace.completion import record_completion

# Appended to the shared process/log probe; result CSV is small. Never inspect
# the potentially huge recorder or import the hardware test module.
PEEK_PROBE = r'''
if path:
 mode=active[0].get('mode') if len(active)==1 else 'peek_burn_in' if os.path.basename(path).startswith('peek_burn_in_qc_ot3') else result.get('mode', 'eight_channel_rail')
 result['mode']=mode
 if mode=='peek_burn_in':
  import csv,io
  result['peek']={}
  reports=re.findall(r'^Results report saved to: (.+)$',head+'\n'+tail,re.M)
  if reports:
   report=Path(reports[-1].strip()).resolve()
   root=Path('/data/testing_data/peek-burn-in').resolve()
   if report.is_relative_to(root) and report.name.endswith('-results.csv'):
    try:
     if report.stat().st_size<=1048576:
      rows=list(csv.reader(io.StringIO(report.read_text())))
      values={row[1]:row[2] for row in rows if len(row)>=3}
      result['peek']={key:values.get(key) for key in ['test_device_id','test_run_id','test_tag','test_time_utc','RUN_STATUS','COMPLETED_CYCLES','EXECUTION_ERROR','EXECUTION_PHASE','CURRENTS_SPEEDS_CHECK_FAIL_REASON','STALL_CHECK_FAIL_REASON','BURN_IN_TEST_RESULTS']}
      result['peek']['report_path']=str(report)
      result['peek']['report_mtime']=report.stat().st_mtime
    except (OSError,ValueError): pass
'''


def _integer(value):
    try:
        return int(value) if str(value).isdigit() else None
    except (TypeError, ValueError):
        return None


def reduce_peek_sample(previous, probe, now):
    processes = probe.get('processes', [])
    if len(processes) > 1:
        return {**previous, 'sampled_at': now, 'conflict': 'multiple_processes'}
    process = processes[0] if processes else None
    if process and process.get('path') != probe.get('path'):
        return {**previous, 'sampled_at': now, 'conflict': 'log_not_current'}
    head, tail, report = probe.get('head', ''), probe.get('tail', ''), probe.get('peek') or {}
    header = re.search(r'Progress: ([\d_]+); cycles: (\d+); trials: (\d+)', head)
    blocks = int(header[2]) if header else _integer((process or {}).get('cycles'))
    target = blocks * 500 if blocks and 0 < blocks <= 1_000_000 else None
    phase = header[1] if header else (process or {}).get('progress')
    if not phase:
        match = re.search(r'_progress-([\d_]+)', report.get('test_tag') or '')
        phase = match[1] if match else None
    checkpoint = _integer(report.get('COMPLETED_CYCLES'))
    if checkpoint is not None and (target is None or not 0 <= checkpoint <= target):
        checkpoint = None
    current = checkpoint
    detail = report.get('EXECUTION_PHASE') or 'initializing'
    # TRIAL x/500 denotes an in-progress plunger pair; x-1 pairs are complete.
    # Trials used in current checks (usually /10) never count as aging cycles.
    positions = re.findall(r'CURRENT\s*=\s*([\d.]+):\s*SPEED\s*=\s*([\d.]+):\s*TRIAL\s*=\s*(\d+)/(\d+):\s*CYCLE\s*=\s*(\d+)', tail)
    if positions and process:
        amps, speed, trial, trials, base = positions[-1]
        trial, trials, base = int(trial), int(trials), int(base)
        if trials == 500 and 1 <= trial <= 500 and base % 500 == 0 and target and base < target:
            current = max(checkpoint or 0, base + trial - 1)
            detail = f'cycling/cycle-{base}'
        elif target and 0 <= base <= target:
            current = max(checkpoint or 0, base)
            detail = f'current-check/cycle-{base}'
    run_status = report.get('RUN_STATUS')
    failed = run_status in ('STOPPED', 'ERROR', 'INTERRUPTED') or 'Traceback (most recent call last):' in tail
    if run_status == 'COMPLETED' and not process and report.get('BURN_IN_TEST_RESULTS') == 'FAIL':
        failed = True
    completed = (run_status == 'COMPLETED' and not process and current == target
                 and target is not None and not failed)
    if run_status == 'COMPLETED' and process:
        detail = 'post-burn-in-current-check'
    process_id = (process or {}).get('id') or previous.get('process_id')
    changed = (previous.get('file_id') != probe.get('file_id') or previous.get('log_path') != probe.get('path')
               or process and previous.get('process_id') != process_id
               or report.get('test_run_id') and previous.get('run_id') != report['test_run_id'])
    state = {} if changed else dict(previous)
    if process and probe.get('mtime'):
        state['updated_at'] = probe['mtime']
    elif (current is not None and current != state.get('current_cycle')) or detail != state.get('progress_detail'):
        state['updated_at'] = probe.get('mtime') if changed else now
    if current is not None and current != state.get('current_cycle'):
        state['history'] = (state.get('history', []) + [dict(at=state['updated_at'], cycle=current)])[-180:]
    # Estimate only after two completed blocks, so current-check overhead is
    # represented. Partial trial speed alone would understate remaining time.
    if checkpoint is not None and checkpoint >= 500:
        h = state.get('estimate_history', [])
        if not h or checkpoint != h[-1]['cycle']:
            state['estimate_history'] = (h + [dict(at=now, cycle=checkpoint)])[-180:]
    reasons = [report.get(k) for k in ('EXECUTION_ERROR', 'CURRENTS_SPEEDS_CHECK_FAIL_REASON', 'STALL_CHECK_FAIL_REASON')]
    reasons = [r for r in reasons if r and r != 'N/A']
    if failed and not reasons:
        reasons = [line.strip() for line in tail.splitlines() if 'ERROR:' in line or 'Error:' in line][-2:]
    state.update(session_id=state.get('session_id') or uuid4().hex, file_id=probe.get('file_id'),
        process_id=process_id, process_running=bool(process), log_path=probe.get('path'), sampled_at=now,
        mode='peek_burn_in', phase=phase.replace('_', '/') + ' Lifetime' if phase else None,
        progress_detail=detail, run_id=report.get('test_run_id'), observed_sn=report.get('test_device_id'),
        current_cycle=current, target_cycles=target, completed=completed, fatal=failed,
        failure='; '.join(reasons) if failed else None, error=None, conflict=None,
        report_path=report.get('report_path'))
    if process and blocks and _integer(process.get('cycles')) != blocks:
        state['conflict'] = 'process_target_mismatch'
    if process and phase and process.get('progress') and process['progress'] != phase:
        state['conflict'] = 'process_stage_mismatch'
    record_completion(state, now, log_modified_at=probe.get('mtime'), initial=bool(changed),
                      newly_completed=completed and not previous.get('completed'))
    return state
