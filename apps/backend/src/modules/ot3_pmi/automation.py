"""Persistent completion-driven PMI uploads; never starts or stops robot motion."""

from __future__ import annotations

import hashlib
import json
import logging
import math
from datetime import datetime, timezone
import os
import shlex
import threading
import time
from functools import lru_cache
from pathlib import Path
from uuid import uuid4

from core.config import DATA_DIR, LIFETIME_TEST_DATA_DIR
from modules.aging_workspace.store import WorkspaceStore, workspace_store
from modules.aging_workspace.sampling import LOG_SAMPLE_INTERVAL
from modules.ot3_pmi.artifacts import read_result_csv, scan_results, validate_result
from modules.ot3_pmi.monitor import pmi_monitor
from modules.aging_validation.ot3_download import aging_ssh_client
from modules.ot3_pmi.uploads import pmi_uploads

logger = logging.getLogger(__name__)
TERMINAL = ("success", "finished", "paused", "failed", "cancelled")
VALIDATION_ERRORS = (
    "invalid_",
    "result_",
    "run_not_successful",
    "csv_",
    "output_",
    "remote_checksum_",
    "file_too_large",
    "report_target_",
    "report_source_",
    "target_already_completed",
    "auto_policy_changed",
    "artifact_",
    "local_artifact_",
)


class PmiAutomation:
    def __init__(
        self,
        path=None,
        *,
        monitor=None,
        uploads=None,
        scanner=scan_results,
        reader=read_result_csv,
        clock=time.time,
        root=None,
        client_factory=aging_ssh_client,
    ):
        self.store = WorkspaceStore(path or Path(DATA_DIR) / "ot3_pmi_automation.sqlite3")
        self.client_factory = client_factory
        self.monitor = monitor
        self.uploads = uploads
        self.scanner = scanner
        self.reader = reader
        self.clock = clock
        self.root = Path(root or Path(LIFETIME_TEST_DATA_DIR) / "ot3_pmi")
        self.worker = uuid4().hex
        self.stopped = threading.Event()
        self.thread = None
        self.heartbeat = None
        with self.store.db() as db:
            db.executescript("""
            CREATE TABLE IF NOT EXISTS policies(ip TEXT PRIMARY KEY,enabled INTEGER NOT NULL,owner TEXT NOT NULL,
                source TEXT NOT NULL,device TEXT NOT NULL,since REAL NOT NULL,next_scan REAL NOT NULL DEFAULT 0,
                lease_owner TEXT NOT NULL DEFAULT '',lease_until REAL NOT NULL DEFAULT 0,error TEXT NOT NULL DEFAULT '');
            CREATE TABLE IF NOT EXISTS launches(owner TEXT,request_key TEXT,ip TEXT,parameters TEXT,command TEXT,config TEXT,PRIMARY KEY(owner,request_key,ip));
            CREATE TABLE IF NOT EXISTS tasks(id TEXT PRIMARY KEY,ip TEXT NOT NULL,run_id TEXT NOT NULL,
                owner TEXT NOT NULL,state TEXT NOT NULL,payload TEXT NOT NULL,upload_id TEXT,
                attempts INTEGER NOT NULL DEFAULT 0,next_attempt REAL NOT NULL DEFAULT 0,
                lease_owner TEXT NOT NULL DEFAULT '',lease_until REAL NOT NULL DEFAULT 0,updated REAL NOT NULL,
                UNIQUE(ip,run_id));
            """)

    def machines(self):
        return (self.monitor or pmi_monitor()).store.public()["devices"]

    def uploader(self):
        return self.uploads or pmi_uploads()

    def configure(self, owner, ip, enabled):
        if not enabled:
            with self.store.db() as db:
                db.execute("UPDATE policies SET enabled=0 WHERE ip=?", (ip,))
            workspace_store().event(
                "ot3_pmi", "automatic_upload_configured", dict(ip=ip, enabled=False, owner=owner)
            )
            return self.public()
        machine = next((m for m in self.machines() if m["ip"] == ip), None)
        if not machine or not machine["enabled"] or not machine["report_sheet"]:
            raise ValueError("configure_report_machine_first")
        if machine["association_conflict"]:
            raise ValueError("machine_association_conflict")
        with self.store.db() as db:
            db.execute("BEGIN IMMEDIATE")
            old = db.execute("SELECT * FROM policies WHERE ip=?", (ip,)).fetchone()
            same = (
                old
                and old["enabled"]
                and enabled
                and old["source"] == machine["spreadsheet_id"]
                and old["device"] == machine["report_sheet"]
            )
            since = old["since"] if same else self.clock()
            # Repeated clicks do not change ownership or pick up older runs.
            account = old["owner"] if same else owner
            db.execute(
                """INSERT INTO policies(ip,enabled,owner,source,device,since) VALUES (?,?,?,?,?,?)
                ON CONFLICT(ip) DO UPDATE SET enabled=excluded.enabled,owner=excluded.owner,source=excluded.source,
                device=excluded.device,since=excluded.since,next_scan=0,error='' """,
                (
                    ip,
                    int(enabled),
                    account,
                    machine["spreadsheet_id"],
                    machine["report_sheet"],
                    since,
                ),
            )
        workspace_store().event(
            "ot3_pmi", "automatic_upload_configured", dict(ip=ip, enabled=enabled, owner=owner)
        )
        return self.public()

    def prepare_launch(self, owner, request_key, machine, mode, phase, cycles, automatic):
        from modules.ot3_pmi.runner import launch_command

        parameters = json.dumps(
            dict(
                mode=mode,
                phase=phase,
                cycles=cycles,
                automatic=automatic,
                device=machine["report_sheet"],
                source=machine["spreadsheet_id"],
            ),
            sort_keys=True,
        )
        with self.store.db() as db:
            db.execute("BEGIN IMMEDIATE")
            old = db.execute(
                "SELECT * FROM launches WHERE owner=? AND request_key=? AND ip=?",
                (owner, request_key, machine["ip"]),
            ).fetchone()
            if old:
                if old["parameters"] != parameters:
                    raise ValueError("request_changed")
                return old["command"], json.loads(old["config"])
            command, config = launch_command(
                mode, cycles, phase, machine["report_sheet"], automatic
            )
            db.execute(
                "INSERT INTO launches VALUES (?,?,?,?,?,?)",
                (owner, request_key, machine["ip"], parameters, command, json.dumps(config)),
            )
        return command, config

    def _record_run_status(self, machine, config):
        """Keep the old status payload populated without enabling discovery.

        Older clients may still read ``policies`` from the automation
        snapshot.  A per-run marker keeps that response compatible, while the
        scanner excludes it so this task can never turn into an IP-wide
        watcher.
        """
        with self.store.db() as db:
            db.execute(
                """INSERT INTO policies(ip,enabled,owner,source,device,since,next_scan,error)
                VALUES (?,?,?,?,?,?,0,'per_run')
                ON CONFLICT(ip) DO UPDATE SET enabled=excluded.enabled,owner=excluded.owner,
                source=excluded.source,device=excluded.device,since=excluded.since,next_scan=0,error='per_run'""",
                (
                    machine["ip"],
                    1,
                    "run:" + config["run_id"],
                    machine["spreadsheet_id"],
                    machine["report_sheet"],
                    self.clock(),
                ),
            )

    def create(self, owner, request_key, machines, mode, phase, cycles, automatic=True):
        from modules.ot3_pmi import runner

        pending = []
        for machine in machines:
            command, config = self.prepare_launch(
                owner, request_key, machine, mode, phase, cycles, automatic
            )
            identifier = hashlib.sha256(f"{machine['ip']}:{config['run_id']}".encode()).hexdigest()
            with self.store.db() as db:
                if db.execute("SELECT 1 FROM tasks WHERE id=?", (identifier,)).fetchone():
                    continue
            if "run_dir" not in config:
                raise ValueError("request_changed")
            if automatic:
                self._record_run_status(machine, config)
            manifest = dict(
                schema_version=1,
                test_type="ot3_pmi",
                runner="platform_file",
                run_id=config["run_id"],
                device=machine["report_sheet"],
                mode=mode,
                phase=phase,
                progress=runner.PHASES[phase],
                target_cycles=cycles,
                completed_cycles=0,
                simulated=False,
                auto_upload=automatic,
                started_at=self.clock(),
                state="queued",
            )
            data = dict(
                manifest=manifest,
                source=machine["spreadsheet_id"],
                device=machine["report_sheet"],
                config=config,
                command=command,
                runner_source=Path(runner.__file__).read_text(),
                managed_launch=True,
                managed_complete=False,
                record_start_dates=True,
                error="",
            )
            pending.append((identifier, machine, config, data))
        with self.store.db() as db:
            db.execute("BEGIN IMMEDIATE")
            for identifier, machine, config, data in pending:
                if db.execute(
                    "SELECT 1 FROM tasks WHERE ip=? AND id!=? AND state NOT IN ('success','finished','failed','cancelled')",
                    (machine["ip"], identifier),
                ).fetchone():
                    raise ValueError("device_busy")
            for identifier, machine, config, data in pending:
                db.execute(
                    "INSERT OR IGNORE INTO tasks(id,ip,run_id,owner,state,payload,updated) VALUES (?,?,?,?,?,?,?)",
                    (
                        identifier,
                        machine["ip"],
                        config["run_id"],
                        owner,
                        "queued",
                        json.dumps(data),
                        self.clock(),
                    ),
                )
        return self.public()

    def end(self, identifier):
        with self.store.db() as db:
            row = db.execute("SELECT * FROM tasks WHERE id=?", (identifier,)).fetchone()
            if (
                not row
                or not db.execute(
                    "UPDATE tasks SET state='cancelled',updated=? WHERE id=? AND state='paused'",
                    (self.clock(), identifier),
                ).rowcount
            ):
                raise ValueError("only_paused_tasks_can_end")
        data = json.loads(row["payload"])
        workspace_store().alert(
            "ot3_pmi",
            identifier,
            "automatic_upload_failed",
            False,
            dict(ip=row["ip"], device=data["device"], source=data["source"]),
        )
        return self.public()

    def public(self):
        with self.store.db() as db:
            policies = [
                dict(r)
                for r in db.execute("SELECT ip,enabled,source,device,since,error FROM policies")
            ]
            tasks = [
                {
                    **dict(r),
                    "payload": {
                        key: value
                        for key, value in json.loads(r["payload"]).items()
                        if key != "runner_source"
                    },
                }
                for r in db.execute(
                    "SELECT id,ip,run_id,state,payload,attempts,updated,upload_id FROM tasks ORDER BY updated DESC LIMIT 100"
                )
            ]
        return dict(policies=policies, tasks=tasks)

    def retry(self, identifier):
        with self.store.db() as db:
            row = db.execute("SELECT * FROM tasks WHERE id=?", (identifier,)).fetchone()
            if not row or row["state"] not in ("paused", "failed"):
                raise ValueError("automatic_task_not_retryable")
            payload = json.loads(row["payload"])
            if payload["manifest"]["state"] in ("failed", "cancelled"):
                raise ValueError("automatic_task_not_retryable")
            payload["error"] = ""
            payload["upload_retries"] = 0
            state = payload.get("resume_state") or (
                "uploading"
                if row["upload_id"]
                else (
                    "starting"
                    if payload.get("managed_launch") and not payload.get("managed_complete")
                    else "downloading"
                )
            )
            db.execute(
                "UPDATE tasks SET state=?,attempts=0,next_attempt=0,payload=? WHERE id=?",
                (state, json.dumps(payload), identifier),
            )
        return self.public()

    def _update(self, task, state, **changes):
        data = {**task["data"], **changes}
        with self.store.db() as db:
            changed = db.execute(
                "UPDATE tasks SET state=?,payload=?,updated=? WHERE id=? AND lease_owner=?",
                (state, json.dumps(data), self.clock(), task["id"], self.worker),
            )
        if changed.rowcount:
            task.update(state=state, data=data)
            if state in TERMINAL:
                workspace_store().alert(
                    "ot3_pmi",
                    task["id"],
                    "automatic_upload_failed",
                    state not in ("success", "finished"),
                    dict(
                        ip=task["ip"],
                        device=data["manifest"]["device"],
                        source=data["source"],
                        run_id=task["run_id"],
                        error=data.get("error", ""),
                    ),
                )

    def _fail(self, task, error):
        message = str(error) or type(error).__name__
        attempts = task["attempts"] + 1
        pause = isinstance(error, ValueError) or attempts >= 4
        self._update(
            task, "paused" if pause else task["state"], error=message, resume_state=task["state"]
        )
        with self.store.db() as db:
            db.execute(
                "UPDATE tasks SET attempts=?,next_attempt=? WHERE id=? AND lease_owner=?",
                (
                    attempts,
                    self.clock() + [60, 300, 900, 900][min(attempts - 1, 3)],
                    task["id"],
                    self.worker,
                ),
            )

    def _scan(self, policy):
        for record in self.scanner(policy["ip"], policy["since"]):
            validate_result(record, completed=False)
            if (
                record["started_at"] < policy["since"]
                or record.get("simulated") is not False
                or record.get("auto_upload") is False
            ):
                continue
            if record.get("state") in ("failed", "cancelled"):
                identifier = hashlib.sha256(
                    f"{policy['ip']}:{record['run_id']}".encode()
                ).hexdigest()
                data = dict(
                    manifest=record,
                    source=policy["source"],
                    device=policy["device"],
                    error=record.get("error") or "run_not_successful",
                )
                with self.store.db() as db:
                    changed = db.execute(
                        "INSERT OR IGNORE INTO tasks(id,ip,run_id,owner,state,payload,updated) VALUES (?,?,?,?,?,?,?)",
                        (
                            identifier,
                            policy["ip"],
                            record["run_id"],
                            policy["owner"],
                            "failed",
                            json.dumps(data),
                            self.clock(),
                        ),
                    )
                if changed.rowcount:
                    workspace_store().alert(
                        "ot3_pmi",
                        identifier,
                        "automatic_upload_failed",
                        True,
                        dict(
                            ip=policy["ip"],
                            device=record["device"],
                            source=policy["source"],
                            error=data["error"],
                        ),
                    )
                continue
            if record.get("state") != "success":
                continue
            validate_result(record, now=self.clock())
            identifier = hashlib.sha256(f"{policy['ip']}:{record['run_id']}".encode()).hexdigest()
            data = dict(manifest=record, source=policy["source"], device=policy["device"], error="")
            state = "queued"
            if record["device"] != policy["device"]:
                data["error"] = "result_device_mismatch"
                state = "paused"
            with self.store.db() as db:
                db.execute(
                    "INSERT OR IGNORE INTO tasks(id,ip,run_id,owner,state,payload,updated) VALUES (?,?,?,?,?,?,?)",
                    (
                        identifier,
                        policy["ip"],
                        record["run_id"],
                        policy["owner"],
                        state,
                        json.dumps(data),
                        self.clock(),
                    ),
                )

    def _check_policy(self, task):
        data = task["data"]
        with self.store.db() as db:
            policy = db.execute("SELECT * FROM policies WHERE ip=?", (task["ip"],)).fetchone()
        machine = next((m for m in self.machines() if m["ip"] == task["ip"]), None)
        # Managed launches are already bound to the exact machine, report
        # device, and run id captured in this task.  Their upload choice is a
        # per-run setting; do not make it depend on the legacy machine-wide
        # policy.  The policy check remains for records discovered by the
        # legacy scanner so existing tasks can finish safely.
        needs_policy = not data.get("managed_launch")
        if (
            not machine
            or not machine["enabled"]
            or machine["spreadsheet_id"] != data["source"]
            or machine["report_sheet"] != data["device"]
            or (
                needs_policy
                and (
                    not policy
                    or not policy["enabled"]
                    or data["manifest"]["started_at"] < policy["since"]
                )
            )
        ):
            raise ValueError("auto_policy_changed")
        if machine["association_conflict"]:
            raise ValueError("machine_association_conflict")

    def _save_start_dates(self, task):
        data = task["data"]
        if not data.get("record_start_dates") or data.get("run_dates_saved"):
            return
        schedule = data.get("run_schedule")
        if schedule is None:
            from modules.ot3_pmi.schedule import stage_schedule

            started_at = data["manifest"].get("started_at")
            if type(started_at) not in (int, float) or not math.isfinite(started_at) or started_at <= 0:
                raise ValueError("invalid_run_start_time")
            schedule = stage_schedule(data["config"]["phase"],
                                      datetime.fromtimestamp(started_at, timezone.utc).isoformat(),
                                      data["config"]["mode"])
            # Freeze before Google writes: retries and restarts reuse the real
            # launch time, regardless of when the backend next polls the task.
            self._update(task, task["state"], run_schedule=schedule)
        self.uploader().record_start_dates(data["source"], data["device"], schedule)
        self._update(task, task["state"], run_dates_saved=True, error="")

    def _managed_run(self, task):
        data = task["data"]
        config = data["config"]
        remote = config["run_dir"]
        if task["state"] == "queued":
            # Same preflight as Gripper: verify the report device before starting hardware.
            if config["automatic"]:
                report = self.uploader().reports().load(data["source"])
                if not any(d["name"] == data["device"] for d in report["devices"]):
                    raise ValueError("report_target_missing")
            self._update(task, "starting", error="")
            return
        ssh = self.client_factory(task["ip"])
        ssh.TIMEOUT = 5
        with ssh.connect() as (client, sftp):
            sftp.get_channel().settimeout(10)
            try:
                with sftp.open(remote + "/status.json", "rb") as stream:
                    status = json.loads(stream.read(65536))
            except FileNotFoundError:
                status = None
            if status is None:
                if data.get("launch_attempted"):
                    if self.clock() - data.get("launch_at", 0) > 90:
                        raise ValueError("launch_unconfirmed_do_not_restart")
                    return
                client.exec_command("mkdir -p " + shlex.quote(remote), timeout=5)[1].read()
                temporary = remote + "/runner.py.tmp"
                with sftp.open(temporary, "w") as stream:
                    stream.write(data["runner_source"])
                sftp.posix_rename(temporary, remote + "/runner.py")
                # Persist before starting: a lost SSH reply must never start the same run twice.
                self._update(
                    task, "starting", launch_attempted=True, launch_at=self.clock(), error=""
                )
                client.exec_command(data["command"], timeout=5)[1].read()
                return
            if not isinstance(status, dict) or any(
                status.get(k) != v
                for k, v in dict(
                    run_id=task["run_id"],
                    device=data["device"],
                    mode=config["mode"],
                    phase=config["phase"],
                    target_cycles=config["cycles"],
                ).items()
            ):
                raise ValueError("result_identity_mismatch")
            if status.get("state") in ("failed", "cancelled"):
                self._update(
                    task,
                    "failed",
                    manifest=status,
                    error=status.get("error") or "run_not_successful",
                )
                return
            if status.get("state") in ("starting", "running"):
                pid = status.get("pid")
                if (
                    type(pid) is not int
                    or pid <= 0
                    or not status.get("birth")
                    or not status.get("boot_id")
                ):
                    raise ValueError("invalid_process_identity")
                try:
                    with sftp.open("/proc/" + str(pid) + "/stat", "rb") as stream:
                        birth = stream.read(16384).decode().rsplit(")", 1)[1].split()[19]
                    with sftp.open("/proc/sys/kernel/random/boot_id", "rb") as stream:
                        boot = stream.read(128).decode().strip()
                except FileNotFoundError:
                    raise ValueError("process_exited_without_result")
                if (birth, boot) != (status["birth"], status["boot_id"]):
                    raise ValueError("process_changed")
                self._update(task, status["state"], manifest=status, error="")
                if status["state"] == "running":
                    with self.store.db() as db:
                        db.execute(
                            "UPDATE tasks SET next_attempt=? WHERE id=? AND lease_owner=?",
                            (self.clock() + LOG_SAMPLE_INTERVAL, task["id"], self.worker),
                        )
                    self._save_start_dates(task)
                return
            validate_result(status, now=self.clock())
            self._update(task, "stabilizing", manifest=status, managed_complete=True, error="")
            self._save_start_dates(task)

    def _step(self, task):
        uploader = self.uploader()
        data = task["data"]
        record = data["manifest"]
        if task["upload_id"]:
            job = uploader.get(task["owner"], task["upload_id"])
            if job["status"] == "success":
                self._update(
                    task,
                    "success",
                    error="",
                    result=dict(
                        target=job["target"], filename=job["filename"], finished=job.get("finished")
                    ),
                )
                return
            if job["status"] == "running":
                self._update(task, "uploading", error="")
                return
        self._check_policy(task)
        if data.get("managed_launch") and not data.get("managed_complete"):
            self._managed_run(task)
            return
        if data.get("managed_launch") and data.get("managed_complete"):
            self._save_start_dates(task)
        if data.get("managed_launch") and not data["config"]["automatic"]:
            self._update(task, "finished", error="")
            return
        if task["upload_id"]:
            # Retry the same immutable reviewed job; do not create another write.
            if job["status"] == "failed":
                if job.get("error", "").startswith(VALIDATION_ERRORS):
                    raise ValueError(job["error"])
                if job.get("error") == "test_process_still_running":
                    uploader.commit(task["owner"], task["upload_id"])
                    self._update(task, "waiting", error=job["error"])
                    with self.store.db() as db:
                        db.execute(
                            "UPDATE tasks SET next_attempt=? WHERE id=?",
                            (self.clock() + 60, task["id"]),
                        )
                    return
                service = uploader.reports()
                with service._lock:
                    fresh = service._fetch(data["source"])
                device = next((d for d in fresh["devices"] if d["name"] == data["device"]), None)
                run = (
                    next(
                        (
                            r
                            for r in device["runs"]
                            if r["stage"] == record["phase"] and r["mode"] == record["mode"]
                        ),
                        None,
                    )
                    if device
                    else None
                )
                if not run:
                    raise ValueError("report_target_missing")
                if run["status"] == "completed" and (run["cycles"] or 0) > 0:
                    raise ValueError("target_already_completed")
                retries = data.get("upload_retries", 0)
                if retries >= 3:
                    raise ValueError("upload_failed: " + (job.get("error") or "unknown"))
                uploader.commit(task["owner"], task["upload_id"])
                self._update(
                    task, "uploading", upload_retries=retries + 1, error=job.get("error", "")
                )
                with self.store.db() as db:
                    db.execute(
                        "UPDATE tasks SET next_attempt=? WHERE id=?",
                        (self.clock() + 60, task["id"]),
                    )
                return
            uploader.commit(task["owner"], task["upload_id"])
            self._update(task, "uploading", error="")
            return
        self._update(task, "downloading", error="")
        content = self.reader(task["ip"], record)
        folder = self.root / task["ip"] / record["run_id"]
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / Path(record["path"]).name
        if path.exists() and hashlib.sha256(path.read_bytes()).hexdigest() != record["sha256"]:
            raise ValueError("local_artifact_changed")
        temporary = path.with_suffix(".part")
        with temporary.open("wb") as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
        report = uploader.reports().load(data["source"])
        device = next((d for d in report["devices"] if d["name"] == data["device"]), None)
        if not device:
            raise ValueError("report_target_missing")
        preview = uploader.review(
            task["owner"],
            data["source"],
            device["sheet_id"],
            record["phase"],
            record["mode"],
            record["target_cycles"],
            content,
            path.name,
        )
        if preview["previous_status"] == "completed" and (preview["previous_cycles"] or 0) > 0:
            raise ValueError("target_already_completed")
        with self.store.db() as db:
            db.execute(
                "UPDATE tasks SET upload_id=? WHERE id=? AND lease_owner=?",
                (preview["id"], task["id"], self.worker),
            )
        self._check_policy(task)
        task["upload_id"] = preview["id"]
        self._update(task, "uploading", local_path=str(path), error="")
        uploader.commit(task["owner"], preview["id"])

    def tick(self):
        machines = {m["ip"]: m for m in self.machines()}
        with self.store.db() as db:
            policies = [
                dict(r)
                for r in db.execute(
                    "SELECT * FROM policies WHERE enabled=1 AND owner NOT LIKE 'run:%' AND next_scan<=?",
                    (self.clock(),),
                )
            ]
        for policy in policies:
            machine = machines.get(policy["ip"])
            if not machine or not machine["enabled"]:
                continue
            with self.store.db() as db:
                claimed = db.execute(
                    "UPDATE policies SET lease_owner=?,lease_until=?,next_scan=? WHERE ip=? AND lease_until<? AND enabled=1 AND since=?",
                    (
                        self.worker,
                        self.clock() + 180,
                        self.clock() + LOG_SAMPLE_INTERVAL,
                        policy["ip"],
                        self.clock(),
                        policy["since"],
                    ),
                )
            if not claimed.rowcount:
                continue
            try:
                self._scan(policy)
                error = ""
            except Exception as exc:
                error = str(exc) or type(exc).__name__
                logger.warning("PMI automatic scan %s: %s", policy["ip"], error)
            with self.store.db() as db:
                db.execute(
                    "UPDATE policies SET error=?,lease_owner='',lease_until=0 WHERE ip=? AND lease_owner=?",
                    (error, policy["ip"], self.worker),
                )
        with self.store.db() as db:
            rows = [
                dict(r)
                for r in db.execute(
                    "SELECT * FROM tasks WHERE state NOT IN ('success','finished','paused','failed','cancelled') AND next_attempt<=? AND lease_until<? ORDER BY updated LIMIT 16",
                    (self.clock(), self.clock()),
                )
            ]
        for row in rows:
            with self.store.db() as db:
                claimed = db.execute(
                    "UPDATE tasks SET lease_owner=?,lease_until=? WHERE id=? AND lease_until<? AND state=? AND upload_id IS ? AND updated=?",
                    (
                        self.worker,
                        self.clock() + 180,
                        row["id"],
                        self.clock(),
                        row["state"],
                        row["upload_id"],
                        row["updated"],
                    ),
                )
            if not claimed.rowcount:
                continue
            task = {**row, "data": json.loads(row["payload"])}
            try:
                self._step(task)
            except Exception as exc:
                self._fail(task, exc)
            finally:
                with self.store.db() as db:
                    db.execute(
                        "UPDATE tasks SET lease_owner='',lease_until=0,next_attempt=MAX(next_attempt,?) WHERE id=? AND lease_owner=?",
                        (self.clock() + 10, row["id"], self.worker),
                    )

    def _renew(self):
        while not self.stopped.wait(20):
            try:
                with self.store.db() as db:
                    for table in ("policies", "tasks"):
                        db.execute(
                            f"UPDATE {table} SET lease_until=? WHERE lease_owner=?",
                            (self.clock() + 180, self.worker),
                        )
            except Exception:
                logger.exception("Could not renew PMI automation lease")

    def start(self):
        if self.thread and self.thread.is_alive():
            return
        self.stopped.clear()

        def loop():
            while not self.stopped.is_set():
                try:
                    self.tick()
                except Exception:
                    logger.exception("PMI automatic upload scheduler failed")
                self.stopped.wait(30)

        self.heartbeat = threading.Thread(target=self._renew, daemon=True, name="pmi-auto-lease")
        self.heartbeat.start()
        self.thread = threading.Thread(target=loop, daemon=True, name="pmi-auto-upload")
        self.thread.start()

    def stop(self):
        self.stopped.set()


@lru_cache(maxsize=1)
def pmi_automation():
    return PmiAutomation()
