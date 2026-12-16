"""Read-only OT3 lifetime monitoring, isolated from uploads and Google snapshots."""
from __future__ import annotations

import base64
import ipaddress
import json
import logging
import os
import re
import shlex
import sqlite3
import threading
import time
from contextlib import contextmanager
from functools import lru_cache
from pathlib import Path
from uuid import uuid4

import requests

from modules.aging_workspace.progress import progress_timeout
from modules.aging_workspace.continuation import matches_continuation, sampled_history
from modules.aging_workspace.sampling import (
    LOG_SAMPLE_INTERVAL as SAMPLE_INTERVAL, IDENTITY_INTERVAL, SAMPLE_TTL,
    IDENTITY_TTL, PROGRESS_TTL, LEASE_SECONDS,
)
from modules.aging_workspace.completion import completion_details, record_completion, valid_time
from core.config import DATA_DIR, ROBOT_HEALTH_PORT
from core.logging import get_logger
from modules.aging_validation.ot3_download import aging_ssh_client
from modules.gripper_pmi_lifetime import TEST_PROGRESS, progress_plan
from modules.robots.api_client.client import OpentronsApiError, OpentronsHttpClient

logger = get_logger(__name__)
LOG_PATH = '/data/logs/gripper-lifetime-console.log'
MAX_READ = 256 * 1024
CYCLE = re.compile(r'\bStarting Test Cycle\s+(\d+)\s*/\s*(\d+)\b', re.I)
COMPLETED = re.compile(r'^\s*(?:->\s*)?(?:(?:Gripper\s+)?Lifetime\s+)?Test\s+(?:Completed|Complete|Finished)(?:\s*[!.]|\s*$)', re.I)
LOG_SN = re.compile(r'''(?:_SN-([A-Za-z0-9._-]+?)_progress-|\bGripper[\s_]+(?:SN|Serial(?:[\s_]*Number)?)["']?\s*[:=]\s*["']?([A-Za-z0-9][A-Za-z0-9._-]{2,127}))''', re.I)
LOG_STAGE = re.compile(r'_progress-(1_8|1_4|1_2|1|2|3)(?:_batch-[A-Za-z0-9-]{1,32})?_(?:life|cap|force)\.csv\b', re.I)
LOG_STAGE_LABEL = re.compile(r'\bLifetime\s+Progress\s*[:=]\s*(1/8|1/4|1/2|1|2|3)\s+Lifetime\b', re.I)
LOG_STARTING_STAGE = re.compile(r'^Lifetime Starting Stage: (0|(?:1/8|1/4|1/2|1|2|3) Lifetime)\s*$')

# Does not import hardware modules, initialize instruments, or execute the test.
PROBE_SCRIPT = '''import os,json,socket,shlex
result={"processes":[],"hostname":socket.gethostname(),"machine_name":None,"file_id":None}
try:
 for line in open("/etc/machine-info"):
  key,separator,value=line.strip().partition("=")
  if separator and key=="PRETTY_HOSTNAME":
   parts=shlex.split(value)
   if parts: result["machine_name"]=" ".join(parts)
except (OSError,ValueError): pass
try:
 s=os.stat("/data/logs/gripper-lifetime-console.log"); result["file_id"]=str(s.st_dev)+":"+str(s.st_ino)
except OSError: pass
try: boot=open("/proc/sys/kernel/random/boot_id").read().strip()
except OSError: boot=""
for pid in os.listdir("/proc"):
 if not pid.isdigit(): continue
 try:
  args=open("/proc/"+pid+"/cmdline","rb").read().decode().strip("\\0").split("\\0")
  if not any(args[i]=="-m" and args[i+1]=="hardware_testing.scripts.gripper_lifetime_test" for i in range(len(args)-1)): continue
  fields=open("/proc/"+pid+"/stat").read().rsplit(")",1)[1].split()
  stdout=os.stat("/proc/"+pid+"/fd/1")
  target=None
  for i,a in enumerate(args):
   if a=="--cycles" and i+1<len(args): target=int(args[i+1])
   elif a.startswith("--cycles="): target=int(a.split("=",1)[1])
  result["processes"].append({"id":boot+":"+pid+":"+fields[19],"target":target,"stdout_id":str(stdout.st_dev)+":"+str(stdout.st_ino)})
 except (OSError,ValueError,IndexError): continue
print(json.dumps(result))
'''

LOCAL_INSTRUMENTS_SCRIPT = '''import urllib.request,urllib.error,json
try:
 opener=urllib.request.build_opener(urllib.request.ProxyHandler({}))
 request=urllib.request.Request("http://127.0.0.1:31950/instruments",headers={"Opentrons-Version":"3"})
 with opener.open(request,timeout=3) as response: payload=json.load(response)
 print(json.dumps({"status":200,"payload":payload}))
except urllib.error.HTTPError as error: print(json.dumps({"status":error.code}))
except Exception: print(json.dumps({"status":0}))
'''


def gripper_serial(payload):
    data = OpentronsHttpClient.unwrap_data(payload)
    if isinstance(data, dict):
        data = data.get('instruments', data.get('data', []))
    serials = []
    for item in data if isinstance(data, list) else []:
        if not isinstance(item, dict):
            continue
        kind = str(item.get('instrumentType', item.get('type', ''))).lower()
        product = ' '.join(str(item.get(k, '')) for k in ('instrumentName', 'instrumentModel', 'name', 'displayName')).lower()
        if kind != 'gripper' and 'gripper' not in product and item.get('mount') not in ('extension', 'gripper'):
            continue
        # An API object id is not a hardware barcode.
        serial = str(item.get('serialNumber') or item.get('serial') or '').strip()
        if serial:
            serials.append(serial)
    if len(serials) > 1:
        raise ValueError('multiple_grippers')
    return serials[0] if serials else None


def empty_run(session_id, file_id):
    return dict(session_id=session_id, file_id=file_id, offset=0, boundary='', partial='',
                current_cycle=None, target_cycles=None, progress_at=None, cycle_observed_at=None,
                phase=None, completed_stage=None, log_sn=None, task_id=None,
                identity_source=None, http_gripper_sn=None, header_scanned=False,
                completed=False, completed_run=None, finished_at=None, completion_time_source=None, fatal=False, history=[], recent_logs=[])


def completed_run(state):
    record = state.get('completed_run')
    if (not record or not state.get('completed') or state.get('fatal')
        or state.get('conflict') or state.get('identity_conflict')):
        return None
    if any(record.get(key) != state.get(key) for key in ('session_id', 'file_id', 'process_id')):
        return None
    return record


def use_log_identity(state, now):
    """Bind log metadata only to the file/process already verified by the reader."""
    sn = state.get('log_sn')
    if not sn or not state.get('file_id') or not state.get('session_id') or state.get('conflict') or state.get('identity_conflict'):
        return False
    if not state.get('process_id'):
        return False
    if state.get('http_gripper_sn') and now - (state.get('http_identity_at') or 0) <= IDENTITY_TTL and state['http_gripper_sn'] != sn:
        state['identity_conflict'] = 'log_sn_mismatch'
        return False
    state.update(gripper_sn=sn, identity_at=now, identity_source='log', identity_error=None)
    return True


def configured_identity(row, state, now):
    sn, source, at = state.get('gripper_sn'), state.get('identity_source'), state.get('identity_at')
    manual = row.get('manual_sn') or ''
    active = bool(manual and state.get('session_id') and row.get('manual_run') == state['session_id'])
    conflict = state.get('identity_conflict') or state.get('conflict')
    if active:
        automatic = [state.get('log_sn')]
        if now - (state.get('identity_at') or 0) <= IDENTITY_TTL:
            automatic.append(state.get('gripper_sn'))
        if now - (state.get('http_identity_at') or 0) <= IDENTITY_TTL:
            automatic.append(state.get('http_gripper_sn'))
        if any(value and value != manual for value in automatic):
            conflict = 'manual_sn_mismatch'
        sn, source, at = manual, 'manual', state.get('sampled_at')
    elif manual and not sn:
        sn, source, at = manual, 'manual', None
    confirmed = bool(sn and at and now - at <= (SAMPLE_TTL if source == 'manual' else IDENTITY_TTL))
    return dict(sn=sn, source=source, at=at, confirmed=confirmed, conflict=conflict,
                manual_active=active, manual_pending=bool(manual and not active))


def parse_lines(state, content: bytes, timestamp: float, *, initial=False):
    """Parse complete lines only. Starting a cycle does not prove its completion."""
    raw = base64.b64decode(state.get('partial') or '') + content
    lines = raw.split(b'\n')
    state['partial'] = base64.b64encode(lines.pop()[-16384:]).decode()
    for raw_line in lines:
        line = raw_line.decode('utf-8', errors='replace').strip('\r')[-2000:]
        if not line.strip():
            continue
        state['recent_logs'] = (state['recent_logs'] + [line])[-30:]
        if line.startswith('Automation Task: '):
            state['task_id'] = line.split(': ', 1)[1].strip()
        if line.startswith('Gripper Result: '):
            try:
                result = json.loads(line.split(': ', 1)[1])
                finished = valid_time(result.get('finished_at'), timestamp)
                if (result.get('schema_version') == 1 and result.get('test_type') == 'gripper'
                    and result.get('task_id') and result['task_id'] == state.get('task_id')
                    and result.get('sn') and result['sn'] == state.get('log_sn')
                    and result.get('phase') and result['phase'] == state.get('phase')
                    and result.get('state') == 'finished' and result.get('exit_code') == 0 and finished):
                    state.update(completed=True, fatal=False, finished_at=finished, completion_time_source='result')
            except (ValueError, TypeError, AttributeError):
                pass
        sn = LOG_SN.search(line)
        if sn:
            serial = next(group for group in sn.groups() if group)
            if serial.casefold() not in {'unknown', 'none', 'null', 'undefined'}:
                if state.get('log_sn') and state['log_sn'] != serial:
                    state['identity_conflict'] = 'log_sn_changed'
                state['log_sn'] = serial
        phase = LOG_STAGE.search(line)
        if phase:
            state['phase'] = phase[1].replace('_', '/') + ' Lifetime'
        phase_label = LOG_STAGE_LABEL.search(line)
        if phase_label:
            state['phase'] = phase_label[1] + ' Lifetime'
        starting_stage = LOG_STARTING_STAGE.fullmatch(line.strip())
        if starting_stage:
            state['completed_stage'] = '' if starting_stage[1] == '0' else starting_stage[1]
        match = CYCLE.search(line)
        if match:
            current, target = map(int, match.groups())
            if not 0 < current <= target <= 100_000_000:
                continue
            reset = state['current_cycle'] is not None and (current < state['current_cycle'] or target != state['target_cycles'])
            if reset:
                # Unknown restart within the same log/process: do not reuse stage binding.
                state.update(session_id=uuid4().hex, history=[], phase=None, completed_stage=None, log_sn=None, task_id=None,
                             gripper_sn=None, identity_at=None, identity_source=None,
                             http_gripper_sn=None, identity_conflict=None, header_scanned=True)
            changed = current != state['current_cycle'] or target != state['target_cycles']
            state.update(current_cycle=current, target_cycles=target, completed=False, fatal=False,
                         finished_at=None, completion_time_source=None, completed_run=None)
            if changed:
                state['cycle_observed_at'] = timestamp
                if not initial:
                    state['progress_at'] = timestamp
                    state['history'] = sampled_history(state['history'] + [{'at': timestamp, 'cycle': current}])
        if COMPLETED.search(line):
            state['completed'] = True
        if line.strip().startswith(('Traceback (most recent call last):', 'Lifetime Test Failed (exit=')):
            state['fatal'] = True
    return state


class LiveStore:
    def __init__(self, path: Path, clock=time.time):
        self.path, self.clock = Path(path), clock
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as db:
            db.execute('PRAGMA journal_mode=WAL')
            db.execute('''CREATE TABLE IF NOT EXISTS aging_live_devices (
                ip TEXT PRIMARY KEY,name TEXT NOT NULL,enabled INTEGER NOT NULL DEFAULT 1,
                snapshot TEXT NOT NULL DEFAULT '{}',owner TEXT NOT NULL DEFAULT '',lease REAL NOT NULL DEFAULT 0,
                binding_run TEXT,binding_sn TEXT,binding_stage TEXT)''')
            db.execute('CREATE TABLE IF NOT EXISTS gripper_continuations (ip TEXT PRIMARY KEY, payload TEXT NOT NULL)')
            db.execute('BEGIN IMMEDIATE')
            columns = {row['name'] for row in db.execute('PRAGMA table_info(aging_live_devices)')}
            for column, definition in [('manual_sn', "TEXT NOT NULL DEFAULT ''"), ('manual_run', 'TEXT'), ('name_explicit', 'INTEGER NOT NULL DEFAULT 0')]:
                if column not in columns:
                    db.execute(f'ALTER TABLE aging_live_devices ADD COLUMN {column} {definition}')

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.path, timeout=5)
        db.row_factory = sqlite3.Row
        try:
            with db:
                yield db
        finally:
            db.close()

    def rows(self):
        with self.connect() as db:
            return [dict(row) for row in db.execute('SELECT * FROM aging_live_devices ORDER BY ip')]

    def continuation(self, row, state, sn, phase):
        if not phase:
            return None
        try:
            expected = progress_plan(phase, state.get('completed_stage'))['current_run_cycles']
        except ValueError:
            return None
        with self.connect() as db:
            saved = db.execute('SELECT payload FROM gripper_continuations WHERE ip=?', (row['ip'],)).fetchone()
        record = json.loads(saved['payload']) if saved else None
        return record if matches_continuation(record, state, sn, phase, expected) else None

    def register_continuation(self, ip, record):
        """Register externally verified prior CSV counts without changing the run."""
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            row = db.execute('SELECT * FROM aging_live_devices WHERE ip=?', (ip,)).fetchone()
            if not row:
                raise ValueError('machine_not_found')
            state = json.loads(row['snapshot'])
            identity = configured_identity(dict(row), state, self.clock())
            if identity['conflict'] or state.get('fatal') or state.get('conflict'):
                raise ValueError('run_conflict')
            phase = state.get('phase')
            expected = progress_plan(phase, state.get('completed_stage'))['current_run_cycles']
            if not matches_continuation(record, state, identity['sn'], phase, expected):
                raise ValueError('continuation_identity_mismatch')
            if not record.get('previous_csv') or not record.get('current_csv'):
                raise ValueError('continuation_evidence_missing')
            db.execute('INSERT INTO gripper_continuations(ip,payload) VALUES (?,?) ON CONFLICT(ip) DO UPDATE SET payload=excluded.payload',
                       (ip, json.dumps(record)))

    def preserve_completed_run(self, row, state, now):
        if completed_run(state) or not state.get('completed') or state.get('fatal') or state.get('conflict'):
            return
        # Recover only the old false-detachment case, and only from a completed
        # archive with the same end timestamp, target, SN and stage binding.
        if (state.get('identity_conflict') in ('mounted_sn_changed', 'log_gripper_missing')
            and not state.get('process_running') and not state.get('http_gripper_sn')
            and row.get('binding_run') and row.get('binding_sn') == row.get('manual_sn')
            and valid_time(state.get('finished_at'), now)):
            path = self.path.parent / 'aging_workspace.sqlite3'
            if path.is_file():
                try:
                    with sqlite3.connect(path.resolve().as_uri() + '?mode=ro', uri=True) as db:
                        batch = db.execute('SELECT payload FROM batches WHERE id=?',
                            (f"gripper:{row['ip']}:gripper:{row['binding_run']}",)).fetchone()
                    old = json.loads(batch[0]) if batch else {}
                    if (old.get('status') == 'finished' and old.get('gripper_sn') == row['binding_sn']
                        and old.get('phase') == row.get('binding_stage')
                        and old.get('target_cycles') == state.get('target_cycles')
                        and old.get('finished_at') == state['finished_at']):
                        state.update(session_id=row['binding_run'], phase=old['phase'], identity_conflict=None)
                        state['completed_run'] = dict(session_id=state['session_id'], file_id=state.get('file_id'),
                            process_id=state.get('process_id'), sn=old['gripper_sn'], phase=old['phase'])
                        return
                except (sqlite3.Error, ValueError, TypeError):
                    logger.warning('Could not recover completed identity for %s', row['ip'])
        identity = configured_identity(row, state, now)
        if identity['conflict'] or not identity['confirmed']:
            return
        phase = state.get('phase')
        if row.get('binding_run') == state.get('session_id') and row.get('binding_sn') == identity['sn']:
            phase = phase or row.get('binding_stage')
        if phase:
            try:
                if (progress_plan(phase, state.get('completed_stage'))['current_run_cycles'] != state.get('target_cycles')
                    and not self.continuation(row, state, identity['sn'], phase)):
                    return
            except ValueError:
                return
        state['completed_run'] = dict(session_id=state.get('session_id'), file_id=state.get('file_id'),
            process_id=state.get('process_id'), sn=identity['sn'], phase=phase)

    def configure(self, ip, name, enabled=True, *, gripper_sn=None, session_id=None):
        ip = str(ipaddress.IPv4Address(ip.strip()))
        if ipaddress.ip_address(ip).is_unspecified or ipaddress.ip_address(ip).is_multicast or ipaddress.ip_address(ip).is_loopback:
            raise ValueError('invalid_ip')
        name = name.strip()
        if len(name) > 120:
            raise ValueError('invalid_name')
        if gripper_sn is not None:
            gripper_sn = gripper_sn.strip()
            if gripper_sn and (not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]{2,127}', gripper_sn) or gripper_sn.lower() in {'unknown', 'none', 'null', 'undefined'}):
                raise ValueError('invalid_gripper_sn')
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            existing = db.execute('SELECT * FROM aging_live_devices WHERE ip=?', (ip,)).fetchone()
            state = json.loads(existing['snapshot']) if existing else {}
            if gripper_sn and state.get('session_id') != session_id:
                raise ValueError('session_changed')
            if db.execute('SELECT COUNT(*) FROM aging_live_devices').fetchone()[0] >= 32 and not db.execute('SELECT 1 FROM aging_live_devices WHERE ip=?', (ip,)).fetchone():
                raise ValueError('too_many_devices')
            db.execute('''INSERT INTO aging_live_devices(ip,name,enabled) VALUES (?,?,?) ON CONFLICT(ip)
                DO UPDATE SET name=excluded.name,enabled=excluded.enabled''', (ip, name, int(enabled)))
            db.execute('UPDATE aging_live_devices SET name_explicit=? WHERE ip=?', (int(bool(name)), ip))
            if gripper_sn is not None:
                db.execute('UPDATE aging_live_devices SET manual_sn=?,manual_run=? WHERE ip=?',
                           (gripper_sn, state.get('session_id') if gripper_sn else None, ip))
                old_sn = configured_identity(dict(existing), state, self.clock())['sn'] if existing else None
                if old_sn != (gripper_sn or state.get('gripper_sn')):
                    db.execute('UPDATE aging_live_devices SET binding_run=NULL,binding_sn=NULL,binding_stage=NULL WHERE ip=?', (ip,))
        return ip

    def remove(self, ip):
        with self.connect() as db:
            db.execute('DELETE FROM aging_live_devices WHERE ip=?', (ip,))
            db.execute('DELETE FROM gripper_continuations WHERE ip=?', (ip,))

    def claim(self, ip, owner):
        with self.connect() as db:
            return db.execute('''UPDATE aging_live_devices SET owner=?,lease=? WHERE ip=? AND enabled=1
                AND (lease<=? OR owner=?)''', (owner, self.clock() + LEASE_SECONDS, ip, self.clock(), owner)).rowcount == 1

    def save(self, ip, owner, state):
        with self.connect() as db:
            updated = db.execute('UPDATE aging_live_devices SET snapshot=?,lease=? WHERE ip=? AND owner=? AND enabled=1',
                                 (json.dumps(state), self.clock() + LEASE_SECONDS, ip, owner)).rowcount == 1
            if updated and state.get('session_id') and state.get('process_id'):
                db.execute("UPDATE aging_live_devices SET manual_run=? WHERE ip=? AND manual_sn!='' AND manual_run IS NULL", (state['session_id'], ip))
            return updated

    def release(self, ip, owner):
        with self.connect() as db:
            db.execute("UPDATE aging_live_devices SET owner='',lease=0 WHERE ip=? AND owner=?", (ip, owner))

    def bind(self, ip, session_id, sn, stage):
        if stage not in TEST_PROGRESS:
            raise ValueError('invalid_stage')
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            row = db.execute('SELECT * FROM aging_live_devices WHERE ip=?', (ip,)).fetchone()
            state = json.loads(row['snapshot']) if row else {}
            identity = configured_identity(dict(row), state, self.clock()) if row else {}
            if not row or not session_id or state.get('session_id') != session_id or not sn or identity['sn'] != sn:
                raise ValueError('session_changed')
            if not identity['confirmed']:
                raise ValueError('identity_unconfirmed')
            if identity['conflict'] or (state.get('log_sn') and state['log_sn'] != sn):
                raise ValueError('identity_conflict')
            if self.clock() - (state.get('sampled_at') or 0) > SAMPLE_TTL or state.get('connection_error'):
                raise ValueError('snapshot_expired')
            if (state.get('target_cycles') != progress_plan(stage, state.get('completed_stage'))['current_run_cycles']
                and not self.continuation(dict(row), state, sn, stage)):
                raise ValueError('stage_target_mismatch')
            db.execute('UPDATE aging_live_devices SET binding_run=?,binding_sn=?,binding_stage=? WHERE ip=?', (session_id, sn, stage, ip))

    def public(self):
        now = self.clock()
        devices = []
        for row in self.rows():
            state = json.loads(row['snapshot'])
            self.preserve_completed_run(row, state, now)
            record = completed_run(state) if not state.get('process_running') else None
            identity = configured_identity(row, state, now)
            stage = state.get('phase')
            # Discard a binding after a restart/SN change even if stored on disk.
            if row['binding_run'] == state.get('session_id') and row['binding_sn'] == identity['sn']:
                stage = stage or row['binding_stage']
            conflict = identity['conflict']
            sn = identity['sn']
            if record:
                sn, stage = record['sn'], record['phase']
                conflict = state.get('conflict')
            if not conflict and state.get('log_sn') and sn and state['log_sn'] != sn:
                conflict = 'log_sn_mismatch'
            continuation = self.continuation(row, state, sn, stage)
            if stage:
                try:
                    expected_cycles = progress_plan(stage, state.get('completed_stage'))['current_run_cycles']
                except ValueError:
                    expected_cycles = None
                if expected_cycles is None or (state.get('target_cycles') != expected_cycles and not continuation):
                    conflict = 'stage_target_mismatch'
            stale = now - (state.get('sampled_at') or 0) > SAMPLE_TTL
            identity_confirmed = identity['confirmed']
            if record:
                identity_confirmed = bool(identity_confirmed and state.get('http_gripper_sn') == sn
                    and now - (state.get('http_identity_at') or 0) <= IDENTITY_TTL)
            status = 'waiting'
            if not row['enabled']: status = 'disabled'
            elif conflict: status = 'conflict'
            elif stale or state.get('connection_error'): status = 'offline'
            elif record: status = 'finished'
            elif not identity_confirmed: status = 'identity_unknown'
            elif state.get('fatal'): status = 'error'
            elif state.get('completed'): status = 'finished'
            elif state.get('process_running') and state.get('progress_at') and now - state['progress_at'] <= progress_timeout(state.get('history', [])): status = 'running'
            elif not state.get('process_running') and state.get('current_cycle'): status = 'stopped'
            association_verified = bool(identity_confirmed and (state.get('process_id') or state.get('log_sn') == sn) and not conflict)
            if status == 'running' and not association_verified:
                status = 'identity_unknown'
            history = sampled_history(state.get('history', []))
            remaining = None
            estimate_at = None
            estimate_source = None
            current, target = state.get('current_cycle'), state.get('target_cycles')
            observed_at = state.get('cycle_observed_at') or state.get('progress_at')
            last_identity = configured_identity(row, state, state.get('sampled_at') or now)
            # Worker restarts clear identity_at before reconnecting. A verified
            # log/process pair still identifies the saved run for an estimate;
            # it does not confirm what is currently mounted on an offline robot.
            saved_log_identity = bool(state.get('process_id') and state.get('log_sn')
                and state['log_sn'] == state.get('gripper_sn'))
            offline_estimate = bool(status == 'offline' and not conflict and not state.get('fatal')
                and not state.get('completed') and (last_identity['confirmed'] or saved_log_identity) and not last_identity['conflict']
                and (state.get('process_id') or state.get('log_sn') == last_identity['sn']))
            if ((status in ('running', 'waiting') and association_verified and state.get('process_running')) or offline_estimate) and current and target and observed_at:
                estimate_at = observed_at
                # The current cycle has only started; include it in remaining work.
                left = max(0, target - current + 1)
                if len(history) >= 2 and history[-1]['at'] - history[0]['at'] >= 30 and history[-1]['cycle'] > history[0]['cycle']:
                    remaining = left * (history[-1]['at'] - history[0]['at']) / (history[-1]['cycle'] - history[0]['cycle'])
                    estimate_source = 'observed'
                else:
                    remaining, estimate_source = left / 19500 * 4.09 * 86400, 'baseline'
            run_current, run_target = current, target
            previous_completed = continuation['previous_completed_cycles'] if continuation else 0
            if continuation:
                current = previous_completed + current if current is not None else None
                target = continuation['phase_target_cycles']
                history = [dict(at=p['at'], cycle=p['cycle'] + previous_completed) for p in history]
            configured_name = row['name'].strip()
            # Older imports saved the Linux hostname as the machine name. Prefer
            # the robot's display name in that case; retain explicit custom names.
            name = configured_name if configured_name and (row['name_explicit'] or configured_name != state.get('hostname')) else state.get('machine_name') or configured_name or ''
            configured_sn = row['manual_sn']
            finished_at, completion_source = completion_details(state, now) if not conflict else (None, None)
            observed_sn = sn if row['enabled'] and identity_confirmed and not stale and not state.get('connection_error') else None
            linked_sn = None
            if not conflict and not (configured_sn and observed_sn and configured_sn != observed_sn):
                linked_sn = configured_sn or observed_sn
            devices.append(dict(ip=row['ip'], name=name, enabled=bool(row['enabled']),
                gripper_sn=sn, identity_source=identity['source'], identity_confirmed=identity_confirmed, session_id=state.get('session_id'), phase=stage,
                configured_gripper_sn=configured_sn, linked_gripper_sn=linked_sn,
                manual_sn_active=identity['manual_active'], manual_sn_pending=identity['manual_pending'],
                association_verified=association_verified,
                status=status, conflict=conflict, current_cycle=current, target_cycles=target,
                previous_completed_cycles=previous_completed, run_current_cycle=run_current, run_target_cycles=run_target,
                percent=round(current / target * 100, 2) if current and target else None,
                updated_at=state.get('progress_at'), sampled_at=state.get('sampled_at'), identity_at=identity['at'],
                finished_at=finished_at, completion_time_source=completion_source,
                completed_gripper_sn=record['sn'] if record else None,
                progress_timeout=progress_timeout(history), remaining_seconds=remaining, estimate_at=estimate_at, estimate_source=estimate_source, history=history,
                recent_logs=state.get('recent_logs', []), error=state.get('connection_error') or (None if identity['manual_active'] else state.get('identity_error'))))
        by_sn = {}
        by_linked_sn = {}
        for device in devices:
            if device['enabled'] and device['identity_confirmed']:
                by_sn.setdefault(device['gripper_sn'], []).append(device)
            if device['linked_gripper_sn']:
                by_linked_sn.setdefault(device['linked_gripper_sn'], []).append(device)
        for matches in by_sn.values():
            if len(matches) > 1:
                for device in matches:
                    device.update(status='conflict', conflict='duplicate_sn', association_verified=False,
                                  linked_gripper_sn=None, remaining_seconds=None, estimate_at=None, estimate_source=None,
                                  finished_at=None, completion_time_source=None)
        for matches in by_linked_sn.values():
            if len(matches) > 1:
                for device in matches:
                    device['linked_gripper_sn'] = None
        return {'devices': devices, 'server_time': now, 'log_path': LOG_PATH, 'poll_seconds': SAMPLE_INTERVAL}


class RemoteReader:
    def __init__(self, ip):
        self.ip, self.context, self.client, self.sftp = ip, None, None, None

    def close(self):
        if self.context:
            try: self.context.__exit__(None, None, None)
            except Exception: pass
        self.context = self.client = self.sftp = None

    def connect(self):
        if self.client and self.client.get_transport() and self.client.get_transport().is_active():
            return
        self.close()
        ssh = aging_ssh_client(self.ip)
        ssh.TIMEOUT = 5
        self.context = ssh.connect()
        self.client, self.sftp = self.context.__enter__()
        self.sftp.get_channel().settimeout(5)

    def identity(self):
        # Direct HTTP, deliberately bypassing barcode provisioning's local simulation.
        # LAN traffic must not follow a Google/API HTTP proxy from the environment.
        try:
            with requests.Session() as session:
                session.trust_env = False
                response = session.get(f'http://{self.ip}:{ROBOT_HEALTH_PORT}/instruments', headers={'Opentrons-Version': '3'}, timeout=3)
                if response.status_code != 200:
                    raise OpentronsApiError('instruments_unavailable', status_code=response.status_code)
                return gripper_serial(response.json())
        except (requests.RequestException, OpentronsApiError):
            # Some deployments expose SSH but not the robot HTTP port. Read the
            # same endpoint over the existing SSH connection; never initialize hardware.
            self.connect()
            _, stdout, _ = self.client.exec_command('python3 -c ' + shlex.quote(LOCAL_INSTRUMENTS_SCRIPT), timeout=5)
            result = json.loads(stdout.read(64 * 1024))
            if result.get('status') != 200:
                raise OpentronsApiError('instruments_unavailable', status_code=result.get('status'))
            return gripper_serial(result['payload'])

    def sample(self, state, now):
        self.connect()
        _stdin, stdout, stderr = self.client.exec_command('python3 -c ' + shlex.quote(PROBE_SCRIPT), timeout=5)
        output = stdout.read(64 * 1024)
        if stdout.channel.recv_exit_status() != 0:
            raise RuntimeError('process_probe_failed')
        probe = json.loads(output)
        processes = probe['processes']
        if len(processes) > 1:
            state.update(conflict='multiple_processes', process_running=False, sampled_at=now)
            return state
        process = processes[0] if processes else None
        file_id = probe['file_id']
        reset = bool(state.get('file_id') != file_id or (process and process['id'] != state.get('process_id')))
        if reset:
            state = {**state, **empty_run(uuid4().hex, file_id), 'identity_conflict': None,
                     'gripper_sn': None, 'identity_at': None}
        state.update(process_id=process['id'] if process else state.get('process_id'), process_running=bool(process),
                     hostname=probe['hostname'], machine_name=probe.get('machine_name') or probe['hostname'], conflict=None)
        if process and process['stdout_id'] != file_id:
            state.update(conflict='log_not_current', sampled_at=now)
            return state
        if not file_id:
            raise FileNotFoundError(LOG_PATH)
        with self.sftp.open(LOG_PATH, 'rb') as file:
            info = file.stat()
            size = info.st_size
            log_modified_at = getattr(info, 'st_mtime', None)
            offset = state.get('offset', 0)
            boundary = base64.b64decode(state.get('boundary') or '')
            replaced = size < offset
            if boundary and size >= offset:
                file.seek(offset - len(boundary))
                replaced = file.read(len(boundary)) != boundary
            if replaced:
                state = {**state, **empty_run(uuid4().hex, file_id), 'identity_conflict': None,
                         'gripper_sn': None, 'identity_at': None}
                offset = 0
            initial = offset == 0
            start = max(0, size - MAX_READ) if initial else offset
            if not state.get('header_scanned') and start:
                # A long-running test's SN is commonly printed only at startup.
                # Scan a bounded header once per file/run, never on each poll.
                file.seek(0)
                header = parse_lines(empty_run('header', file_id), file.read(MAX_READ), now, initial=True)
                if header.get('identity_conflict'):
                    state['identity_conflict'] = header['identity_conflict']
                if header.get('log_sn'):
                    if state.get('log_sn') and state['log_sn'] != header['log_sn']:
                        state['identity_conflict'] = 'log_sn_changed'
                    else:
                        state['log_sn'] = header['log_sn']
                state['phase'] = state.get('phase') or header.get('phase')
                state['task_id'] = state.get('task_id') or header.get('task_id')
                if state.get('completed_stage') is None:
                    state['completed_stage'] = header.get('completed_stage')
            state['header_scanned'] = True
            file.seek(start)
            content = file.read(MAX_READ)
            end = start + len(content)
            if start and initial:
                content = content.partition(b'\n')[2]
            was_completed = state.get('completed', False)
            parse_lines(state, content, now, initial=initial)
            if state.get('current_cycle') and 'cycle_observed_at' not in state:
                # Snapshots saved before this field was added may only have the last sample time.
                state['cycle_observed_at'] = state.get('progress_at') or state.get('sampled_at') or now
            state['offset'] = end
            file.seek(max(0, end - 64))
            state['boundary'] = base64.b64encode(file.read(min(end, 64))).decode()
        state['log_modified_at'] = log_modified_at
        if process and process['target'] and state.get('target_cycles') and process['target'] != state['target_cycles']:
            state['conflict'] = 'process_target_mismatch'
        record_completion(state, now, log_modified_at=log_modified_at if end == size else None,
                          newly_completed=not was_completed and state.get('completed', False), initial=initial)
        state.update(sampled_at=now, connection_error=None)
        return state


class LiveMonitor:
    def __init__(self, store, reader_factory=RemoteReader):
        self.store, self.reader_factory = store, reader_factory
        self.stop_event = threading.Event()
        self.lock = threading.Lock()
        self.scheduler = None
        self.workers = {}
        self.owner = uuid4().hex

    def start(self):
        with self.lock:
            if self.scheduler and self.scheduler.is_alive(): return
            self.stop_event.clear()
            self.scheduler = threading.Thread(target=self._schedule, name='aging-live-monitor', daemon=True)
            self.scheduler.start()

    def stop(self):
        self.stop_event.set()
        if self.scheduler: self.scheduler.join(timeout=3)
        with self.lock: workers = list(self.workers.values())
        for worker in workers: worker.join(timeout=1)

    def _schedule(self):
        while not self.stop_event.is_set():
            try:
                for row in self.store.rows():
                    ip = row['ip']
                    with self.lock:
                        if not row['enabled'] or (ip in self.workers and self.workers[ip].is_alive()): continue
                        if not self.store.claim(ip, self.owner): continue
                        thread = threading.Thread(target=self._collect, args=(ip,), name=f'aging-live-{ip}', daemon=True)
                        self.workers[ip] = thread
                        thread.start()
            except Exception:
                logger.exception('Aging live monitor scheduler failed')
            self.stop_event.wait(2)

    def _collect(self, ip):
        reader = self.reader_factory(ip)
        try:
            row = next((row for row in self.store.rows() if row['ip'] == ip), None)
            if row is None: return
            state = json.loads(row['snapshot'])
            # Revalidate identity after a worker restart; persisted samples age normally.
            state.update(identity_at=None)
            identity_due = 0
            while not self.stop_event.is_set() and self.store.claim(ip, self.owner):
                now = self.store.clock()
                try:
                    old_session = state.get('session_id')
                    state = reader.sample(state, now)
                    current_row = next((r for r in self.store.rows() if r['ip'] == ip), row)
                    self.store.preserve_completed_run(current_row, state, now)
                    if old_session != state.get('session_id'): identity_due = 0
                    log_identity = False if completed_run(state) and not state.get('process_running') else use_log_identity(state, now)
                    if now >= identity_due:
                        try:
                            sn = reader.identity()
                            state.update(http_gripper_sn=sn, http_identity_at=now)
                            if completed_run(state) and not state.get('process_running'):
                                # Current mounting can change after a completed test;
                                # it does not alter the identity of that past run.
                                state.update(gripper_sn=sn, identity_at=now if sn else None,
                                    identity_source='instruments' if sn else None,
                                    identity_error=None if sn else 'gripper_not_found')
                            elif log_identity and sn != state['log_sn']:
                                state['identity_conflict'] = 'log_sn_mismatch' if sn else 'log_gripper_missing'
                            elif not log_identity and sn and state.get('gripper_sn') and sn != state['gripper_sn']:
                                state.update(identity_conflict='mounted_sn_changed', session_id=uuid4().hex, history=[],
                                             progress_at=None, cycle_observed_at=None, phase=None)
                            if not log_identity and not (completed_run(state) and not state.get('process_running')):
                                state.update(gripper_sn=sn, identity_at=now if sn else None, identity_source='instruments' if sn else None, identity_error=None if sn else 'gripper_not_found')
                        except Exception as exc:
                            code = getattr(exc, 'status_code', None)
                            state['identity_error'] = None if log_identity else f'instruments_http_{code}' if code else type(exc).__name__
                            if isinstance(exc, ValueError) and str(exc) == 'multiple_grippers':
                                state['identity_conflict'] = 'multiple_grippers'
                        identity_due = now + IDENTITY_INTERVAL
                except Exception as exc:
                    reader.close()
                    state['connection_error'] = type(exc).__name__
                if not self.store.save(ip, self.owner, state): break
                from modules.aging_workspace.store import workspace_store
                try:
                    workspace_store().observe("gripper", [d for d in self.store.public()["devices"] if d["ip"] == ip])
                except Exception:
                    logging.getLogger(__name__).exception('Could not record Gripper operation history')
                self.stop_event.wait(SAMPLE_INTERVAL)
        finally:
            reader.close()
            self.store.release(ip, self.owner)


@lru_cache(maxsize=1)
def live_monitor():
    path = Path(os.getenv('PRODUCTION_PLATFORM_AGING_LIVE_DB_PATH', str(Path(DATA_DIR) / 'aging_live_progress.sqlite3')))
    return LiveMonitor(LiveStore(path))


def start_live_monitor():
    live_monitor().start()


def stop_live_monitor():
    if live_monitor.cache_info().currsize:
        live_monitor().stop()
