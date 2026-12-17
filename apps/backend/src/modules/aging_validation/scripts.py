"""Aging-only script library and bounded SSH execution. Legacy commands are unchanged."""
from __future__ import annotations

import hashlib
import ipaddress
import json
import os
import shlex
import sqlite3
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from uuid import uuid4
from zoneinfo import ZoneInfo

from core.config import DATA_DIR
from modules.aging_validation.ot3_download import aging_ssh_client

OUTPUT_LIMIT = 200_000
BUILTINS = [
    dict(id='date', name='date', command='date', description='', tag='general', source='builtin'),
    dict(id='identity', name='identity', command='hostname; cat /etc/machine-info', description='', tag='general', source='builtin'),
    dict(id='log', name='log', command='tail -n 80 /data/logs/gripper-lifetime-console.log', description='', tag='general', source='builtin'),
    dict(id='process', name='process', command="ps -ef | grep '[g]ripper_lifetime_test'", description='', tag='general', source='builtin'),
]


def command_text(value):
    value = str(value or '').strip()
    if not value or len(value) > 20000 or '\x00' in value:
        raise ValueError('invalid_command')
    return value


def device_ip(value):
    ip = ipaddress.IPv4Address(str(value).strip())
    if ip.is_unspecified or ip.is_loopback or ip.is_multicast:
        raise ValueError('invalid_ip')
    return str(ip)


def environment(device=None, progress=''):
    now = datetime.now(ZoneInfo('Asia/Shanghai'))
    device = device or {}
    sn = device.get('linked_gripper_sn', device.get('configured_gripper_sn') or device.get('gripper_sn'))
    return dict(DATE=now.strftime('%Y-%m-%d %H:%M:%S'), DATE_EPOCH=str(int(now.timestamp())), DATE_TIMEZONE='Asia/Shanghai',
                OT3_IP=device.get('ip', ''), MACHINE_NAME=device.get('name', ''),
                GRIPPER_SN=sn or '', LIFETIME_PROGRESS=progress, PMI_REPORT_DEVICE=device.get('report_sheet',''))


def inject(command, values):
    return '; '.join(f'export {key}={shlex.quote(str(value))}' for key, value in values.items()) + '; ' + command


def collect_output(channel, timeout, *, clock=time.monotonic, pause=time.sleep):
    """Drain both streams before waiting for exit, including after the output cap."""
    deadline = clock() + timeout
    output = [bytearray(), bytearray()]
    truncated = False
    while True:
        received = False
        for index, ready, receive in [(0, channel.recv_ready, channel.recv), (1, channel.recv_stderr_ready, channel.recv_stderr)]:
            # Fairness keeps stderr and the deadline responsive under nonstop stdout.
            for _ in range(8):
                if not ready(): break
                chunk = receive(32768)
                if not chunk: break
                received = True
                remaining = OUTPUT_LIMIT - len(output[index])
                output[index].extend(chunk[:max(0, remaining)])
                truncated = truncated or len(chunk) > remaining
        if channel.exit_status_ready() and not channel.recv_ready() and not channel.recv_stderr_ready():
            code = channel.recv_exit_status()
            return code, [value.decode('utf-8', errors='replace') for value in output], truncated, False
        if clock() >= deadline:
            channel.close()
            return None, [value.decode('utf-8', errors='replace') for value in output], truncated, True
        if not received: pause(.02)


class ScriptStore:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as db:
            db.execute('PRAGMA journal_mode=WAL')
            db.execute('''CREATE TABLE IF NOT EXISTS scripts(id TEXT PRIMARY KEY,name TEXT NOT NULL,
                command TEXT NOT NULL,description TEXT NOT NULL,tag TEXT NOT NULL,updated_at REAL NOT NULL)''')
            db.execute('''CREATE TABLE IF NOT EXISTS executions(id TEXT PRIMARY KEY,request_key TEXT NOT NULL,
                owner TEXT NOT NULL,ip TEXT NOT NULL,fingerprint TEXT NOT NULL,command TEXT NOT NULL,
                started REAL NOT NULL,lease REAL NOT NULL,result TEXT,UNIQUE(owner,request_key,ip))''')

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        try:
            with db: yield db
        finally: db.close()

    def library(self):
        with self.connect() as db:
            custom = [dict(row, source='custom') for row in db.execute('SELECT * FROM scripts ORDER BY updated_at DESC')]
        return {'builtin_commands': BUILTINS, 'custom_commands': custom}

    def save_script(self, name, command, description='', tag='general', script_id=None):
        name, description, command = name.strip(), description.strip(), command_text(command)
        if not name or len(name) > 80 or len(description) > 500 or tag not in {'general', 'risk'}:
            raise ValueError('invalid_script')
        with self.connect() as db:
            if script_id:
                if not db.execute('UPDATE scripts SET name=?,command=?,description=?,tag=?,updated_at=? WHERE id=?',
                                  (name, command, description, tag, time.time(), script_id)).rowcount:
                    raise KeyError(script_id)
            else:
                script_id = uuid4().hex
                db.execute('INSERT INTO scripts VALUES (?,?,?,?,?,?)', (script_id, name, command, description, tag, time.time()))
        return next(item for item in self.library()['custom_commands'] if item['id'] == script_id)

    def delete_script(self, script_id):
        with self.connect() as db:
            if not db.execute('DELETE FROM scripts WHERE id=?', (script_id,)).rowcount:
                raise KeyError(script_id)

    def reserve(self, owner, request_key, ip, command, timeout, values):
        digest = hashlib.sha256(json.dumps([command, timeout, values], sort_keys=True).encode()).hexdigest()
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            old = db.execute('SELECT * FROM executions WHERE owner=? AND request_key=? AND ip=?', (owner, request_key, ip)).fetchone()
            if old:
                # DATE changes between retries; compare the submitted command and
                # stable target variables separately through the request fingerprint.
                if old['fingerprint'] != digest: raise ValueError('request_changed')
                if old['result']: return old['id'], json.loads(old['result'])
                raise ValueError('execution_in_progress')
            if db.execute('SELECT 1 FROM executions WHERE ip=? AND result IS NULL AND lease>?', (ip, time.time())).fetchone():
                raise ValueError('device_busy')
            identifier = uuid4().hex
            db.execute('INSERT INTO executions VALUES (?,?,?,?,?,?,?,?,NULL)',
                       (identifier, request_key, owner, ip, digest, command, time.time(), time.time() + timeout + 60))
            return identifier, None

    def finish(self, identifier, result):
        with self.connect() as db:
            db.execute('UPDATE executions SET result=?,lease=0 WHERE id=?', (json.dumps(result), identifier))
            db.execute('DELETE FROM executions WHERE id IN (SELECT id FROM executions WHERE result IS NOT NULL ORDER BY started DESC LIMIT -1 OFFSET 100)')

    def history(self, owner):
        with self.connect() as db:
            rows = db.execute('SELECT result FROM executions WHERE owner=? AND result IS NOT NULL ORDER BY started DESC LIMIT 20', (owner,))
            return [json.loads(row['result']) for row in rows]


class ScriptRunner:
    def __init__(self, store, client_factory=aging_ssh_client):
        self.store, self.client_factory = store, client_factory

    def run_one(self, *, owner, request_key, ip, command, timeout, values):
        # Time variables intentionally excluded so an HTTP retry remains idempotent.
        stable_values = {k: v for k, v in values.items() if k not in {'DATE', 'DATE_EPOCH'}}
        identifier, cached = self.store.reserve(owner, request_key, ip, command, timeout, stable_values)
        if cached is not None: return cached
        started = time.monotonic()
        result = dict(id=identifier, ip=ip, name=values.get('MACHINE_NAME', ''), command=command, environment=values,
                      started_at=datetime.now(timezone.utc).isoformat(), exit_code=None, stdout='', stderr='',
                      output_truncated=False, timed_out=False, success=False)
        try:
            ssh = self.client_factory(ip)
            ssh.TIMEOUT = min(timeout, 10)
            with ssh.connect() as (client, _sftp):
                _, stdout, _stderr = client.exec_command(inject(command, values), timeout=timeout)
                remaining = max(.01, timeout - (time.monotonic() - started))
                code, streams, truncated, timed_out = collect_output(stdout.channel, remaining)
                result.update(exit_code=code, stdout=streams[0], stderr=streams[1], output_truncated=truncated,
                              timed_out=timed_out, success=code == 0 and not timed_out)
        except Exception as exc:
            result['error'] = type(exc).__name__
        result.update(finished_at=datetime.now(timezone.utc).isoformat(), duration_ms=round((time.monotonic() - started) * 1000))
        self.store.finish(identifier, result)
        return result

    def execute(self, *, owner, request_key, ips, command, timeout=30, progress='', devices=()):
        command = command_text(command)
        ips = list(dict.fromkeys(device_ip(ip) for ip in ips))
        if not 1 <= len(ips) <= 16 or not 1 <= timeout <= 300:
            raise ValueError('invalid_request')
        if progress and progress not in ('1/8 Lifetime', '1/4 Lifetime', '1/2 Lifetime', '1 Lifetime', '2 Lifetime', '3 Lifetime'):
            raise ValueError('invalid_progress')
        if not request_key or len(request_key) > 128:
            raise ValueError('invalid_request_key')
        by_ip = {device['ip']: device for device in devices}
        def run(ip):
            try:
                return self.run_one(owner=owner, request_key=request_key, ip=ip, command=command, timeout=timeout,
                                    values=environment(by_ip.get(ip, {'ip': ip}), progress))
            except ValueError as exc:
                return dict(ip=ip, success=False, error=str(exc), stdout='', stderr='', exit_code=None)
        with ThreadPoolExecutor(max_workers=min(4, len(ips)), thread_name_prefix='aging-script') as pool:
            results = list(pool.map(run, ips))
        success_count = sum(result['success'] for result in results)
        return {'results': results, 'total': len(results), 'success_count': success_count, 'failed_count': len(results) - success_count}


@lru_cache(maxsize=1)
def script_runner():
    path = Path(os.getenv('PRODUCTION_PLATFORM_AGING_SCRIPTS_DB_PATH', str(Path(DATA_DIR) / 'aging_scripts.sqlite3')))
    return ScriptRunner(ScriptStore(path))
