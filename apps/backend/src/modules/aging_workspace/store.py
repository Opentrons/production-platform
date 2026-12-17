from __future__ import annotations

import json
import sqlite3
import time
from contextlib import contextmanager
from functools import lru_cache
from pathlib import Path
from uuid import uuid4

from core.config import DATA_DIR


class WorkspaceStore:
    def __init__(self, path, clock=time.time):
        self.path, self.clock = Path(path), clock
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.db() as db:
            db.executescript("""
                PRAGMA journal_mode=WAL;
                CREATE TABLE IF NOT EXISTS settings(kind TEXT PRIMARY KEY,source TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS batches(id TEXT PRIMARY KEY,kind TEXT,ip TEXT,mode TEXT,
                    started REAL,updated REAL,ended REAL,payload TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS alerts(id TEXT PRIMARY KEY,kind TEXT,identity TEXT,
                    reason TEXT,active INTEGER,created REAL,updated REAL,payload TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS acknowledgements(alert_id TEXT,owner TEXT,PRIMARY KEY(alert_id,owner));
                CREATE TABLE IF NOT EXISTS events(id TEXT PRIMARY KEY,kind TEXT,at REAL,action TEXT,payload TEXT);
            """)

    @contextmanager
    def db(self):
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        try:
            with db:
                yield db
        finally:
            db.close()

    def source(self, kind, default):
        with self.db() as db:
            row = db.execute("SELECT source FROM settings WHERE kind=?", (kind,)).fetchone()
        return row["source"] if row else default

    def set_source(self, kind, source, owner):
        with self.db() as db:
            db.execute(
                "INSERT INTO settings VALUES (?,?) ON CONFLICT(kind) DO UPDATE SET source=excluded.source",
                (kind, source),
            )
        self.event(kind, "source_changed", dict(source=source, owner=owner))

    def event(self, kind, action, payload):
        with self.db() as db:
            db.execute(
                "INSERT INTO events VALUES (?,?,?,?,?)",
                (uuid4().hex, kind, self.clock(), action, json.dumps(payload)),
            )

    def alert(self, kind, identity, reason, active, payload):
        now = self.clock()
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            old = db.execute(
                "SELECT * FROM alerts WHERE kind=? AND identity=? AND reason=? ORDER BY created DESC LIMIT 1",
                (kind, identity, reason),
            ).fetchone()
            if active and (not old or not old["active"]):
                db.execute(
                    "INSERT INTO alerts VALUES (?,?,?,?,?,?,?,?)",
                    (uuid4().hex, kind, identity, reason, 1, now, now, json.dumps(payload)),
                )
            elif old and old["active"]:
                db.execute(
                    "UPDATE alerts SET active=?,updated=?,payload=? WHERE id=?",
                    (int(active), now, json.dumps(payload), old["id"]),
                )

    def observe(self, kind, devices):
        now = self.clock()
        completed_sessions = set()
        if kind == "ot3_pmi":
            with self.db() as db:
                for event in db.execute(
                    "SELECT payload FROM events WHERE kind=? AND action='upload_success' ORDER BY at DESC LIMIT 1000",
                    (kind,),
                ):
                    for session in json.loads(event["payload"]).get("sessions", []):
                        completed_sessions.add((session["ip"], session["session_id"]))
        for device in devices:
            channels = device.get("channels") or [device]
            for channel in channels:
                identity = f"{device['ip']}:{channel.get('mode','gripper')}"
                status = channel.get("status", "unknown")
                payload = dict(
                    device=device.get("name") or device["ip"],
                    ip=device["ip"],
                    source=device.get("spreadsheet_id"),
                    report=device.get("report_sheet") or device.get("gripper_sn"),
                    phase=channel.get("phase"),
                    mode=channel.get("mode"),
                    status=status,
                )
                reasons = (
                    "offline",
                    "error",
                    "conflict",
                    "waiting",
                    "stopped",
                    "missing",
                    "unbound",
                )
                for reason in reasons:
                    active = status == reason
                    if (
                        reason == "stopped"
                        and (device["ip"], channel.get("session_id")) in completed_sessions
                    ):
                        active = False
                    if reason == "waiting":
                        active = active and channel.get("current_cycle") is not None
                    if reason == "conflict":
                        active = active or bool(device.get("association_conflict"))
                    if reason == "unbound":
                        active = (
                            bool(channel.get("session_id"))
                            and not channel.get("phase")
                            and status in ("running", "waiting", "stopped")
                        )
                    self.alert(kind, identity, reason, active, payload)
                session = channel.get("session_id")
                if not session:
                    continue
                batch_id = f"{kind}:{identity}:{session}"
                snapshot = {**payload, **channel}
                with self.db() as db:
                    db.execute("BEGIN IMMEDIATE")
                    old = db.execute(
                        "SELECT payload FROM batches WHERE id=?", (batch_id,)
                    ).fetchone()
                    db.execute(
                        "UPDATE batches SET ended=updated WHERE kind=? AND ip=? AND mode=? AND id!=? AND ended IS NULL",
                        (kind, device["ip"], channel.get("mode", "gripper"), batch_id),
                    )
                    db.execute(
                        "INSERT INTO batches VALUES (?,?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET updated=excluded.updated,payload=excluded.payload,ended=CASE WHEN excluded.ended IS NOT NULL THEN COALESCE(batches.ended,excluded.ended) ELSE batches.ended END",
                        (
                            batch_id,
                            kind,
                            device["ip"],
                            channel.get("mode", "gripper"),
                            now,
                            now,
                            now if status in ("finished", "stopped") else None,
                            json.dumps(snapshot),
                        ),
                    )
                if not old or json.loads(old["payload"]).get("status") != status:
                    self.event(kind, "status_changed", snapshot)

    def forget(self, kind, ip):
        with self.db() as db:
            db.execute(
                "UPDATE alerts SET active=0,updated=? WHERE kind=? AND identity LIKE ? AND active=1",
                (self.clock(), kind, ip + ":%"),
            )
            db.execute(
                "UPDATE batches SET ended=COALESCE(ended,updated) WHERE kind=? AND ip=?", (kind, ip)
            )
        self.event(kind, "machine_removed", dict(ip=ip))

    def acknowledge(self, identifier, owner):
        with self.db() as db:
            db.execute("INSERT OR IGNORE INTO acknowledgements VALUES (?,?)", (identifier, owner))

    def read(self, owner, kind=None):
        where, args = (" WHERE kind=?", [kind]) if kind else ("", [])
        with self.db() as db:
            alerts = db.execute(
                "SELECT a.*, EXISTS(SELECT 1 FROM acknowledgements k WHERE k.alert_id=a.id AND k.owner=?) AS acknowledged FROM alerts a"
                + (" WHERE a.kind=?" if kind else "")
                + " ORDER BY active DESC,updated DESC LIMIT 100",
                [owner, *args],
            ).fetchall()
            batches = db.execute(
                "SELECT * FROM batches" + where + " ORDER BY updated DESC LIMIT 100", args
            ).fetchall()
            events = db.execute(
                "SELECT * FROM events" + where + " ORDER BY at DESC LIMIT 100", args
            ).fetchall()
        unpack = lambda rows: [{**dict(r), "payload": json.loads(r["payload"])} for r in rows]
        return dict(alerts=unpack(alerts), batches=unpack(batches), events=unpack(events))


@lru_cache(maxsize=1)
def workspace_store():
    return WorkspaceStore(Path(DATA_DIR) / "aging_workspace.sqlite3")
