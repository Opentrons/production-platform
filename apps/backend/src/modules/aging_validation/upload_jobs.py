from __future__ import annotations

import hashlib
import json
import logging
import os
import sqlite3
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager, nullcontext
from dataclasses import asdict
from pathlib import Path
from typing import Callable
from urllib.parse import urlsplit

from core.config import DATA_DIR, GOOGLE_GRIPPER_PMI_SPREADSHEET_ID, LIFETIME_GOOGLE_PROXY_CONFIG
from core.google import GoogleDriver
from core.google.sheet_upload import SheetWriteState
from modules.gripper_pmi_lifetime import upload_config, upload_target
from modules.aging_validation.folder_files import parse_filename
from modules.aging_validation.dashboard_cache import invalidate_dashboard
from modules.aging_validation.ot3_files import LifetimeOt3Files


logger = logging.getLogger(__name__)


def lifetime_google_driver() -> GoogleDriver:
    """Optionally share production.py's proxy settings without changing process env."""
    if not LIFETIME_GOOGLE_PROXY_CONFIG:
        return GoogleDriver()
    try:
        config = json.loads(Path(LIFETIME_GOOGLE_PROXY_CONFIG).read_text(encoding='utf-8'))
        proxy = str(config.get('proxy') or '').strip()
        parsed = urlsplit(proxy)
        if parsed.scheme not in {'http', 'https', 'socks5', 'socks5h'} or not parsed.hostname:
            raise ValueError()
    except (OSError, ValueError, AttributeError):
        raise ValueError('寿命上传代理配置无效，请检查 PRODUCTION_PLATFORM_LIFETIME_GOOGLE_PROXY_CONFIG。') from None
    logger.info('Lifetime upload uses a fixed proxy from its dedicated configuration')
    return GoogleDriver(proxy_url=proxy)


class LifetimeUploadJobs:
    """Durable local queue; browser requests never wait for Google Sheets writes."""

    def __init__(self, path: Path, driver_factory: Callable = lifetime_google_driver, upload: Callable = upload_config):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        self.driver_factory, self.upload = driver_factory, upload
        self.lock = threading.RLock()
        # This module uploads to one configured Google file. One worker preserves
        # workbook order and reuses a warm connection between files and retries.
        self.executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix='lifetime-upload')
        self.worker = threading.local()
        with self.connect() as db:
            db.execute('PRAGMA journal_mode=WAL')
            db.execute('''CREATE TABLE IF NOT EXISTS jobs (
                id TEXT PRIMARY KEY, owner TEXT NOT NULL, request_key TEXT NOT NULL,
                fingerprint TEXT NOT NULL, target TEXT NOT NULL, params TEXT NOT NULL,
                content BLOB NOT NULL, status TEXT NOT NULL, written INTEGER NOT NULL DEFAULT 0,
                total INTEGER NOT NULL DEFAULT 0, checkpoint TEXT NOT NULL DEFAULT '{}',
                result TEXT, error TEXT NOT NULL DEFAULT '', updated REAL NOT NULL, runner_pid INTEGER NOT NULL DEFAULT 0,
                UNIQUE(owner, request_key))''')
            db.execute('CREATE INDEX IF NOT EXISTS jobs_target_updated ON jobs(target,updated)')
            db.execute('BEGIN IMMEDIATE')
            columns = {column[1] for column in db.execute('PRAGMA table_info(jobs)')}
            if 'phase' not in columns:
                db.execute("ALTER TABLE jobs ADD COLUMN phase TEXT NOT NULL DEFAULT ''")
            if 'reviewed' not in columns:
                db.execute('ALTER TABLE jobs ADD COLUMN reviewed INTEGER NOT NULL DEFAULT 0')
            db.execute('''CREATE TABLE IF NOT EXISTS upload_targets (
                target TEXT PRIMARY KEY, job_id TEXT NOT NULL, filename TEXT NOT NULL
            )''')
            # Confirmed chunks are durable. After a restart the user can resume explicitly.
            for job_id, pid in db.execute("SELECT id,runner_pid FROM jobs WHERE status IN ('queued','uploading')"):
                try:
                    if not pid:
                        raise ProcessLookupError()
                    os.kill(pid, 0)
                except ProcessLookupError:
                    db.execute("UPDATE jobs SET status='error',error='服务已重启，请重试以继续上传。' WHERE id=?", (job_id,))

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.path, timeout=30)
        try:
            with db:
                yield db
        finally:
            db.close()

    def get(self, job_id: str, owner: str) -> dict:
        with self.connect() as db:
            db.row_factory = sqlite3.Row
            row = db.execute('SELECT id,status,written,total,error,result,phase FROM jobs WHERE id=? AND owner=?', (job_id, owner)).fetchone()
        if row is None:
            raise KeyError(job_id)
        return {'id': row['id'], 'status': row['status'], 'rows_written': row['written'],
                'total_rows': row['total'], 'error': row['error'],
                'phase': row['phase'],
                'result': json.loads(row['result']) if row['result'] else None}

    def list(self, owner):
        with self.connect() as db:
            db.row_factory = sqlite3.Row
            rows = db.execute('''SELECT id,status,phase,written,total,error,params,updated FROM jobs
                                 WHERE owner=? ORDER BY updated DESC LIMIT 50''', (owner,)).fetchall()
        result = []
        for row in rows:
            params = json.loads(row['params'])
            result.append(dict(id=row['id'], status=row['status'], phase=row['phase'], rows_written=row['written'],
                               total_rows=row['total'], error=row['error'], updated_at=row['updated'],
                               filename=params['filename'], serial_number=params['serial_number'],
                               progress=params['progress'], test_type=params['test_type'],
                               source_ip=params.get('ot3_source', {}).get('ip')))
        return result

    @staticmethod
    def target_key(params):
        return f"{GOOGLE_GRIPPER_PMI_SPREADSHEET_ID}:{params['serial_number'].strip()}:{params['progress'].strip()}:{params['test_type'].strip().lower()}"

    def review(self, driver, targets):
        spreadsheet = GOOGLE_GRIPPER_PMI_SPREADSHEET_ID
        sheets = {item['title']: item for item in driver.get_sheet_metadata(spreadsheet, retry_safe=True)}
        titles = []
        ranges = []
        for target in targets:
            sn, title = upload_target(target['serial_number'], target['progress'], target['test_type'])
            if sn not in sheets:
                raise ValueError(f'找不到设备工作表：{sn}')
            titles.append(title)
            if title in sheets:
                grid = sheets[title].get('gridProperties') or {}
                last = driver.column_name(min(grid.get('columnCount') or 1, 12))
                ranges.append(f"'{title}'!A1:{last}{min(grid.get('rowCount') or 1, 32)}")
        values = iter(driver.read_spreadsheet_ranges(spreadsheet, ranges)) if ranges else iter(())
        reviews = []
        with self.connect() as db:
            for target, title in zip(targets, titles):
                key = self.target_key(target)
                latest = db.execute('SELECT job_id,filename FROM upload_targets WHERE target=?', (key,)).fetchone()
                if not latest:
                    previous = db.execute("SELECT id,params FROM jobs WHERE target=? AND status='success' ORDER BY updated DESC LIMIT 1", (key,)).fetchone()
                    if previous:
                        latest = (previous[0], json.loads(previous[1])['filename'])
                sheet = sheets.get(title)
                rows = next(values) if sheet else []
                occupied = any(cell != '' for row in rows for cell in row)
                filename = latest[1] if latest and occupied else None
                identity = parse_filename(filename) if filename else None
                token = hashlib.sha256(json.dumps([key, sheet, rows, latest], sort_keys=True).encode()).hexdigest()
                reviews.append(dict(source_sheet=title, occupied=occupied, previous_file=filename,
                                    previous_run=identity['run'] if identity else None, review_token=token))
        return reviews

    def start(self, owner: str, request_key: str, params: dict, content: bytes) -> dict:
        digest = hashlib.sha256(json.dumps(params, sort_keys=True).encode() + content).hexdigest()
        target = self.target_key(params)
        with self.lock, self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            # Keep successful results for idempotency but discard old file payloads.
            db.execute("DELETE FROM jobs WHERE status IN ('success','error') AND updated < ?", (time.time() - 7 * 86400,))
            existing = db.execute('SELECT id,fingerprint FROM jobs WHERE owner=? AND request_key=?', (owner, request_key)).fetchone()
            if existing:
                if existing[1] != digest:
                    raise ValueError('上传配置已改变，请重新提交。')
                return self.get(existing[0], owner)
            if db.execute("SELECT 1 FROM jobs WHERE target=? AND status IN ('queued','uploading')", (target,)).fetchone():
                raise ValueError('该目标工作表已有上传任务，请等待完成。')
            active = db.execute("SELECT COUNT(*) FROM jobs WHERE status IN ('queued','uploading')").fetchone()[0]
            stored = db.execute("""SELECT COALESCE(SUM(MAX(LENGTH(content),
                COALESCE(json_extract(params,'$.ot3_source.size'),0))),0)
                FROM jobs WHERE status<>'success'""").fetchone()[0]
            size = params['ot3_source']['size'] if 'ot3_source' in params else len(content)
            if active >= 8 or stored + size > 256 * 1024 * 1024:
                raise ValueError('上传队列已满，请等待现有任务完成后重试。')
            job_id = uuid.uuid4().hex
            db.execute('INSERT INTO jobs (id,owner,request_key,fingerprint,target,params,content,status,updated,runner_pid) VALUES (?,?,?,?,?,?,?,?,?,?)',
                       (job_id, owner, request_key, digest, target, json.dumps(params), content, 'queued', time.time(), os.getpid()))
        self.executor.submit(self._run, job_id)
        return self.get(job_id, owner)

    def retry(self, job_id: str, owner: str) -> dict:
        with self.lock, self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            row = db.execute('SELECT status,target,updated,params,phase FROM jobs WHERE id=? AND owner=?', (job_id, owner)).fetchone()
            if row is None:
                raise KeyError(job_id)
            if row[0] != 'error':
                return self.get(job_id, owner)
            if row[4] == 'review_required' and json.loads(row[3])['test_type'] != 'life':
                raise ValueError('需要重新预览目标工作表并提交新任务。')
            if db.execute("SELECT COUNT(*) FROM jobs WHERE status IN ('queued','uploading')").fetchone()[0] >= 8:
                raise ValueError('上传队列已满，请等待现有任务完成后重试。')
            if db.execute("SELECT 1 FROM jobs WHERE target=? AND id!=? AND status IN ('queued','uploading')", (row[1], job_id)).fetchone():
                raise ValueError('该目标工作表已有上传任务，请等待完成。')
            # Another upload may have replaced this target after the failed attempt.
            # In that case previous row checkpoints cannot be reused.
            newer = db.execute('SELECT 1 FROM jobs WHERE target=? AND id!=? AND updated>?', (row[1], job_id, row[2])).fetchone()
            if newer:
                if json.loads(row[3]).get('review_token') and json.loads(row[3])['test_type'] != 'life':
                    raise ValueError('目标工作表已有较新的任务，请重新预览并提交。')
                db.execute("UPDATE jobs SET checkpoint='{}', written=0 WHERE id=?", (job_id,))
            db.execute("UPDATE jobs SET status='queued',phase='',error='',updated=?,runner_pid=? WHERE id=?", (time.time(), os.getpid(), job_id))
        self.executor.submit(self._run, job_id)
        return self.get(job_id, owner)

    def _claim(self, job_id: str) -> bool:
        """Serialize the same workbook even across multiple backend processes."""
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            row = db.execute('SELECT target,status FROM jobs WHERE id=?', (job_id,)).fetchone()
            if row is None or row[1] != 'queued':
                return False
            prefix = row[0].split(':', 1)[0] + ':'
            busy = db.execute("SELECT id,runner_pid FROM jobs WHERE id!=? AND status='uploading' AND substr(target,1,?)=?",
                              (job_id, len(prefix), prefix)).fetchall()
            for busy_id, pid in busy:
                try:
                    if not pid:
                        raise ProcessLookupError()
                    os.kill(pid, 0)
                    return False
                except ProcessLookupError:
                    db.execute("UPDATE jobs SET status='error',error='服务已重启，请重试以继续上传。' WHERE id=?", (busy_id,))
            db.execute("UPDATE jobs SET status='uploading',updated=? WHERE id=?", (time.time(), job_id))
            return True

    def _run(self, job_id: str) -> None:
        while not self._claim(job_id):
            with self.connect() as db:
                row = db.execute('SELECT status FROM jobs WHERE id=?', (job_id,)).fetchone()
            if row is None or row[0] != 'queued':
                return
            time.sleep(.25)
        started = time.monotonic()
        with self.connect() as db:
            db.row_factory = sqlite3.Row
            row = db.execute('SELECT * FROM jobs WHERE id=?', (job_id,)).fetchone()
        state = SheetWriteState(**json.loads(row['checkpoint']))

        def progress(written, total):
            with self.connect() as db:
                db.execute('UPDATE jobs SET written=?,total=?,checkpoint=?,updated=? WHERE id=?',
                           (written, total, json.dumps(asdict(state)), time.time(), job_id))
        try:
            params = json.loads(row['params'])
            content = row['content']
            ot3_source = params.pop('ot3_source', None)
            review_token = params.pop('review_token', None)
            params.pop('allow_unverified', False)
            manual_selection = params.pop('direct_life', False)
            if manual_selection and (params['test_type'] not in ('life', 'cap', 'force') or not params['filename'].lower().endswith('.csv')):
                raise ValueError('直接上传仅支持 life、cap、force 类型的 CSV 文件。')
            direct_life = params['test_type'] == 'life'
            if direct_life or manual_selection:
                review_token = None
            def phase(value):
                with self.connect() as db:
                    db.execute('UPDATE jobs SET phase=? WHERE id=?', (value, job_id))
            if ot3_source and not content:
                phase('reading_ot3')
                content = LifetimeOt3Files(ot3_source['ip']).read(
                    ot3_source['relative'], ot3_source['size'], ot3_source['modified_at'],
                    serial_number=params['serial_number'], progress=params['progress'], test_type=params['test_type'],
                    stable=not (manual_selection or direct_life and params.get('advance_next_stage', True)),
                    match_identity=not manual_selection,
                )
                with self.connect() as db:
                    db.execute('UPDATE jobs SET content=?,updated=? WHERE id=?', (content, time.time(), job_id))
            if not hasattr(self.worker, 'driver'):
                self.worker.driver = self.driver_factory()
            driver = self.worker.driver
            # Never share a transport across workers. Within a worker reuse it
            # for the whole batch; pin the proxy until this file is finished.
            session = getattr(driver, 'upload_session', nullcontext)
            with session():
                if review_token:
                    phase('validating')
                if review_token and not row['reviewed']:
                    current, = self.review(driver, [params])
                    if current['review_token'] != review_token:
                        phase('review_required')
                        raise ValueError('目标工作表在确认后发生变化，请重新预览并提交。')
                    with self.connect() as db:
                        db.execute('UPDATE jobs SET reviewed=1 WHERE id=?', (job_id,))
                phase('writing')
                result = self.upload(driver=driver, **params, content=content, write_state=state, on_progress=progress)
            invalidate_dashboard(result.get('spreadsheet_id'))
            with self.connect() as db:
                db.execute("UPDATE jobs SET status='success',result=?,checkpoint=?,content=X'',updated=? WHERE id=?",
                           (json.dumps(result), json.dumps(asdict(state)), time.time(), job_id))
                db.execute('INSERT OR REPLACE INTO upload_targets VALUES (?,?,?)', (row['target'], job_id, params['filename']))
            logger.info('Lifetime upload completed job=%s rows=%s seconds=%.2f', job_id, result['rows_written'], time.monotonic() - started)
        except Exception as exc:
            logger.exception('Lifetime upload failed job=%s confirmed_rows=%s seconds=%.2f', job_id, state.confirmed_rows, time.monotonic() - started)
            with self.connect() as db:
                db.execute("UPDATE jobs SET status='error',error=?,checkpoint=?,updated=? WHERE id=?",
                           (str(exc), json.dumps(asdict(state)), time.time(), job_id))


_jobs: LifetimeUploadJobs | None = None
_jobs_lock = threading.Lock()


def lifetime_upload_jobs() -> LifetimeUploadJobs:
    global _jobs
    with _jobs_lock:
        if _jobs is None:
            _jobs = LifetimeUploadJobs(Path(DATA_DIR) / 'lifetime_uploads.sqlite3')
        return _jobs
