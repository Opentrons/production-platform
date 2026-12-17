from __future__ import annotations

import json
import logging
import os
import sqlite3
import time
import uuid
from contextlib import contextmanager
from functools import lru_cache
from pathlib import Path

from core.config import DATA_DIR


class DashboardCache:
    """Persistent snapshots with cross-process refresh leases and invalidation generations."""

    def __init__(self, path: Path, ttl: int = 600, clock=time.time):
        self.path, self.ttl, self.clock = Path(path), ttl, clock
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as db:
            db.execute('PRAGMA journal_mode=WAL')
            db.execute('''CREATE TABLE IF NOT EXISTS dashboard_snapshots (
                id TEXT PRIMARY KEY, payload TEXT, fetched REAL NOT NULL DEFAULT 0,
                revision INTEGER NOT NULL DEFAULT 0, generation INTEGER NOT NULL DEFAULT 0,
                synced_generation INTEGER NOT NULL DEFAULT 0, owner TEXT NOT NULL DEFAULT '',
                lease_until REAL NOT NULL DEFAULT 0, retry_after REAL NOT NULL DEFAULT 0,
                error TEXT NOT NULL DEFAULT '')''')

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        try:
            with db:
                yield db
        finally:
            db.close()

    def read(self, spreadsheet_id: str):
        with self.connect() as db:
            row = db.execute('SELECT * FROM dashboard_snapshots WHERE id=?', (spreadsheet_id,)).fetchone()
        if row is None:
            return None
        result = dict(row)
        try:
            result['data'] = json.loads(result['payload']) if result['payload'] else None
        except ValueError:
            result['data'] = None
        result['fresh'] = bool(result['data'] and not result['error'] and result['generation'] == result['synced_generation'] and self.clock() - result['fetched'] < self.ttl)
        return result

    def claim(self, spreadsheet_id: str):
        now, owner = self.clock(), uuid.uuid4().hex
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            db.execute('INSERT OR IGNORE INTO dashboard_snapshots(id) VALUES (?)', (spreadsheet_id,))
            row = db.execute('SELECT generation,lease_until FROM dashboard_snapshots WHERE id=?', (spreadsheet_id,)).fetchone()
            if row['lease_until'] > now:
                return None
            db.execute('UPDATE dashboard_snapshots SET owner=?,lease_until=? WHERE id=?', (owner, now + 600, spreadsheet_id))
        return owner, row['generation']

    def save(self, spreadsheet_id, reservation, data):
        owner, generation = reservation
        with self.connect() as db:
            db.execute('''UPDATE dashboard_snapshots SET payload=?,fetched=?,revision=revision+1,
                synced_generation=?,owner='',lease_until=0,retry_after=0,error=''
                WHERE id=? AND owner=?''', (json.dumps(data, ensure_ascii=False), self.clock(), generation, spreadsheet_id, owner))
            db.execute('''DELETE FROM dashboard_snapshots WHERE id IN (
                SELECT id FROM dashboard_snapshots WHERE id!=? AND lease_until<=? ORDER BY fetched DESC LIMIT -1 OFFSET 31
            )''', (spreadsheet_id, self.clock()))
        return self.read(spreadsheet_id)

    def fail(self, spreadsheet_id, reservation, error):
        with self.connect() as db:
            db.execute("UPDATE dashboard_snapshots SET owner='',lease_until=0,retry_after=?,error=? WHERE id=? AND owner=?",
                       (self.clock() + 60, str(error)[:2000], spreadsheet_id, reservation[0]))

    def invalidate(self, spreadsheet_id):
        with self.connect() as db:
            db.execute("UPDATE dashboard_snapshots SET generation=generation+1,retry_after=0,error='' WHERE id=?", (spreadsheet_id,))

    def response(self, snapshot, *, cached=True, refreshing=False):
        return {**snapshot['data'], 'cached': cached, 'stale': not snapshot['fresh'],
                'cache_error': snapshot['error'] or None,
                'cache': {'ttl_seconds': self.ttl, 'age_seconds': max(0, int(self.clock() - snapshot['fetched'])),
                          'refreshing': refreshing, 'invalidated': snapshot['generation'] != snapshot['synced_generation']}}


@lru_cache(maxsize=1)
def dashboard_cache():
    path = Path(os.getenv('PRODUCTION_PLATFORM_LIFETIME_DASHBOARD_CACHE_PATH', str(Path(DATA_DIR) / 'lifetime_dashboard_cache.sqlite3')))
    ttl = max(30, min(86400, int(os.getenv('PRODUCTION_PLATFORM_LIFETIME_DASHBOARD_CACHE_SECONDS', '600'))))
    return DashboardCache(path, ttl)


def invalidate_dashboard(spreadsheet_id):
    if not spreadsheet_id:
        return
    try:
        dashboard_cache().invalidate(spreadsheet_id)
    except Exception:
        # A successfully uploaded test must not be reported as failed because
        # the optional overview cache was unavailable.
        logging.getLogger(__name__).exception('Could not invalidate lifetime dashboard cache')
