from __future__ import annotations

import csv
import hashlib
import io
import json
import logging
import re
from urllib.parse import urlparse
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from functools import lru_cache
from uuid import uuid4

from core.config import DATA_DIR
from core.google import GoogleDriver
from modules.aging_workspace.store import WorkspaceStore, workspace_store
from modules.ot3_pmi.schedule import next_stage_schedule
from modules.ot3_pmi.reports import pmi_reports, cell, find_header, number, source_identity, STAGES


def report_version(run):
    fields = {
        key: run.get(key)
        for key in ("status", "cycles", "source_sheet_id", "stalls", "mean", "max_abs")
    }
    return hashlib.sha256(json.dumps(fields, sort_keys=True).encode()).hexdigest()


MAX_SIZE = 32 * 1024 * 1024
CSV_COLUMNS = [
    "cycle",
    "time (h:m:s)",
    "xy stall",
    "y stall",
    "z_l stall",
    "z_r stall",
    "cycle stalls",
    "total stalls",
    "open-loop position",
    "encoder position",
    "difference x (mm)",
    "difference y (mm)",
    "difference z (mm)",
]


def validate_csv(content, device, mode, expected):
    if len(content) > MAX_SIZE:
        raise ValueError("file_too_large")
    rows = list(csv.reader(io.StringIO(content.decode("utf-8-sig"))))
    while rows and not any(rows[-1]):
        rows.pop()
    if cell(rows, 0, 1) != device or cell(rows, 1, 1) != mode:
        raise ValueError("csv_device_or_mode_mismatch")
    index, mapping = find_header(
        rows,
        {"cycle", "difference x (mm)", "difference y (mm)", "difference z (mm)", "total stalls"},
    )
    if index is None:
        raise ValueError("csv_header_missing")
    # LT has 13 columns; HT inserts pick-up current at C and has 14 columns.
    expected_columns = CSV_COLUMNS.copy()
    if mode == "high_throughput_1000":
        expected_columns.insert(2, "pick up current (a)")
    if index != 9 or [v.strip().lower() for v in rows[index]] != expected_columns:
        raise ValueError("csv_layout_mismatch")
    cycles = []
    previous_stalls = 0
    previous_elapsed = -1
    for i in range(index + 1, len(rows)):
        if not any(rows[i]):
            raise ValueError(f"csv_invalid_row_{i+1}")
        duration = cell(rows, i, mapping["time (h:m:s)"]).split(":")
        if not 3 <= len(duration) <= 5 or any(not part.isdigit() for part in duration):
            raise ValueError(f"csv_invalid_time_row_{i+1}")
        weights = {3: (3600, 60, 1), 4: (86400, 3600, 60, 1), 5: (604800, 86400, 3600, 60, 1)}
        elapsed = sum(int(part) * weight for part, weight in zip(duration, weights[len(duration)]))
        if elapsed < previous_elapsed or int(duration[-1]) >= 60 or int(duration[-2]) >= 60:
            raise ValueError(f"csv_invalid_time_row_{i+1}")
        previous_elapsed = elapsed
        if mode == "high_throughput_1000":
            current = number(cell(rows, i, mapping["pick up current (a)"]))
            if current is None or current <= 0:
                raise ValueError(f"csv_invalid_row_{i+1}")
        cycle = number(cell(rows, i, mapping["cycle"]))
        values = [number(cell(rows, i, mapping[f"difference {a} (mm)"])) for a in "xyz"]
        stalls = number(cell(rows, i, mapping["total stalls"]))
        if (
            cycle is None
            or not cycle.is_integer()
            or any(v is None for v in values)
            or stalls is None
            or stalls < 0
            or not stalls.is_integer()
        ):
            raise ValueError(f"csv_invalid_row_{i+1}")
        cycle_stalls = number(cell(rows, i, mapping["cycle stalls"]))
        if (
            cycle_stalls is None
            or cycle_stalls < 0
            or not cycle_stalls.is_integer()
            or stalls != previous_stalls + cycle_stalls
        ):
            raise ValueError(f"csv_stall_count_mismatch_row_{i+1}")
        previous_stalls = stalls
        cycles.append(int(cycle))
    if cycles != list(range(1, len(cycles) + 1)) or len(cycles) != expected:
        raise ValueError("csv_incomplete_or_duplicate_cycles")
    return rows


class PmiUploads:
    def __init__(self, path=None, service=None):
        self.store = WorkspaceStore(path or Path(DATA_DIR) / "ot3_pmi_uploads.sqlite3")
        self.service = service
        self.executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="ot3-pmi-upload")
        self.lock = threading.Lock()
        self.worker = uuid4().hex
        self._heartbeat_stop = threading.Event()
        with self.store.db() as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute(
                "CREATE TABLE IF NOT EXISTS uploads(id TEXT PRIMARY KEY,owner TEXT,target TEXT,status TEXT,updated REAL,payload TEXT,content BLOB)"
            )
            columns = {r["name"] for r in db.execute("PRAGMA table_info(uploads)")}
            for name, typ in [("lease_owner", "TEXT"), ("lease_until", "REAL")]:
                if name not in columns:
                    db.execute(f"ALTER TABLE uploads ADD COLUMN {name} {typ}")

        threading.Thread(target=self._heartbeat, daemon=True, name="pmi-upload-lease").start()

    def _heartbeat(self):
        while not self._heartbeat_stop.wait(20):
            try:
                with self.store.db() as db:
                    db.execute(
                        "UPDATE uploads SET lease_until=? WHERE status='running' AND lease_owner=?",
                        (time.time() + 120, self.worker),
                    )
            except Exception:
                logging.getLogger(__name__).exception("Could not renew upload lease")

    def _assert_lease(self, identifier, *progress):
        with self.store.db() as db:
            row = db.execute("SELECT * FROM uploads WHERE id=?", (identifier,)).fetchone()
        if (
            not row
            or row["status"] != "running"
            or row["lease_owner"] != self.worker
            or row["lease_until"] < time.time()
        ):
            raise ValueError("upload_lease_lost")

    def reports(self):
        return self.service or pmi_reports()

    def targets(self, source):
        source = source.strip()
        if re.fullmatch(r"[A-Za-z0-9_-]{20,}", source):
            sid = source
        else:
            parsed = urlparse(source)
            match = re.fullmatch(r"/spreadsheets/d/([A-Za-z0-9_-]+)(?:/.*)?", parsed.path)
            if parsed.scheme != "https" or parsed.hostname != "docs.google.com" or not match:
                raise ValueError("invalid_report_source")
            sid = match[1]
        sheets = self.reports().driver.get_sheet_metadata(sid)
        by_name = {s["title"]: s for s in sheets}
        devices = {}
        for sheet in sheets:
            stage, device, mode = source_identity(sheet["title"])
            if not device:
                continue
            entry = devices.setdefault(device, dict(
                name=device, sheet_id=by_name.get(device, sheet)["sheetId"], targets=[]
            ))
            entry["targets"].append(dict(stage=stage, mode=mode,
                                        title=sheet["title"], sheet_id=sheet["sheetId"]))
        return dict(spreadsheet_id=sid, devices=list(devices.values()), stages=list(STAGES),
                    url=f"https://docs.google.com/spreadsheets/d/{sid}/edit")

    def upload(self, owner, source, sheet_id, stage, mode, content, filename, completed_at=None, next_mode=None):
        schedule = next_stage_schedule(stage, completed_at, next_mode)
        targets = self.targets(source)
        device = next((d for d in targets["devices"] if d["sheet_id"] == sheet_id), None)
        target = next((t for t in device["targets"] if t["stage"] == stage and t["mode"] == mode), None) if device else None
        if target is None:
            raise ValueError("report_target_missing")
        self.manual_rows(content, device["name"], stage, mode, filename)
        identifier = uuid4().hex
        payload = dict(id=identifier, direct=True, source=targets["spreadsheet_id"],
                       sheet_id=sheet_id, raw_sheet_id=target["sheet_id"], device=device["name"],
                       stage=stage, mode=mode, target=target["title"], filename=filename,
                       owner=owner, created=time.time(), error="", next_schedule=schedule)
        with self.store.db() as db:
            db.execute("INSERT INTO uploads(id,owner,target,status,updated,payload,content) VALUES (?,?,?,?,?,?,?)",
                       (identifier, owner, f"{payload['source']}:{payload['target']}", "review",
                        time.time(), json.dumps(payload), content))
        return self.commit(owner, identifier)

    @staticmethod
    def manual_rows(content, device, stage, mode, filename):
        if len(content) > MAX_SIZE:
            raise ValueError("file_too_large")
        rows = list(csv.reader(io.StringIO(content.decode("utf-8-sig"))))
        if cell(rows, 0, 1) != device or cell(rows, 1, 1) != mode:
            raise ValueError("csv_device_or_mode_mismatch")
        # Standard Gantry filenames carry the lifetime stage. Older local files
        # without this marker use the explicitly selected stage.
        progress = re.search(r"_progress-(1_4|1_2|3_4|1_1)(?:[_.]|$)", Path(filename).name)
        if progress and dict(zip(("1_4", "1_2", "3_4", "1_1"), STAGES))[progress[1]] != stage:
            raise ValueError("csv_stage_mismatch")
        return rows

    def _write_direct(self, identifier, row, payload):
        targets = self.targets(payload["source"])
        device = next((d for d in targets["devices"] if d["name"] == payload["device"]), None)
        target = next((t for t in device["targets"] if t["stage"] == payload["stage"] and t["mode"] == payload["mode"]), None) if device else None
        if target is None or target["sheet_id"] != payload["raw_sheet_id"]:
            raise ValueError("report_target_missing")
        rows = self.manual_rows(row["content"], payload["device"], payload["stage"], payload["mode"], payload["filename"])
        updates = self._direct_report_updates(payload)
        driver = GoogleDriver(allow_interactive_auth=False)
        self._assert_lease(identifier)
        driver.replace_sheet_values(payload["source"], target["title"], rows,
                                    on_progress=lambda *p: self._assert_lease(identifier, *p))
        self._assert_lease(identifier)
        if updates:
            driver.update_spreadsheet_values(payload["source"], updates, retry_safe=True)

    def _direct_report_updates(self, payload):
        # Dates and current status go to the device report, never the raw CSV.
        schedule = payload.get("next_schedule")
        report_driver = self.reports().driver
        metadata = report_driver.get_sheet_metadata(payload["source"])
        report_sheet = next((s for s in metadata if s["title"] == payload["device"]), None)
        updates = {}
        scheduled = False
        if report_sheet:
            title = report_driver._quote_sheet_title(payload["device"])
            ranges = report_driver.read_spreadsheet_ranges(payload["source"], [f"{title}!A1:Q200"])
            values = ranges[0] if ranges else []
            index, columns = find_header(values, {"status", "lifetime", "mode"})
            if index is not None:
                for i in range(index + 1, len(values)):
                    # Precision tables repeat lifetime/mode; only use task rows.
                    stage = cell(values, i, columns["lifetime"])
                    if stage not in STAGES:
                        continue
                    source_col = columns.get("data source sheet", columns.get("数据源工作表"))
                    inferred = source_identity(cell(values, i, source_col)) if source_col is not None else (None, None, None)
                    mode = cell(values, i, columns["mode"]) or inferred[2]
                    if stage == payload["stage"] and mode == payload["mode"]:
                        status_col = chr(ord("A") + columns["status"])
                        updates.setdefault(f"{title}!{status_col}{i+1}", "Completed")
                    if schedule and not scheduled and stage == schedule["stage"] and mode == schedule["mode"]:
                        if "start date" not in columns or "end date" not in columns:
                            raise ValueError("next_stage_dates_missing")
                        for field, key in (("start date", "start"), ("end date", "end")):
                            column = chr(ord("A") + columns[field])
                            updates[f"{title}!{column}{i+1}"] = schedule[key]
                        scheduled = True
                    # End after the eight task rows, before precision statistics.
                    if stage == STAGES[-1] and mode == "high_throughput_1000":
                        break
        if schedule and not scheduled:
            raise ValueError("next_stage_dates_missing")
        return updates

    def record_start_dates(self, source, device, schedule):
        try:
            updates = self._direct_report_updates(dict(
                source=source, device=device, stage=None, mode=None, next_schedule=schedule
            ))
        except ValueError as exc:
            if str(exc) == "next_stage_dates_missing":
                raise ValueError("run_dates_missing") from exc
            raise
        driver = GoogleDriver(allow_interactive_auth=False)
        driver.update_spreadsheet_values(source, updates, retry_safe=True)
        try:
            self.reports().cache.invalidate(source)
        except Exception:
            logging.getLogger(__name__).exception("Could not invalidate PMI dashboard cache")

    def review(self, owner, source, sheet_id, stage, mode, expected, content, filename):
        service = self.reports()
        report = service.load(source)
        # Preview must describe live report cells, never a stale cached replacement target.
        with service._lock:
            report = service._fetch(report["spreadsheet_id"])
        device = next((d for d in report["devices"] if d["sheet_id"] == sheet_id), None)
        run = (
            next((r for r in device["runs"] if r["stage"] == stage and r["mode"] == mode), None)
            if device
            else None
        )
        if not run or run["source_sheet_id"] is None:
            raise ValueError("report_target_missing")
        if source_identity(run["source_sheet"]) != (stage, device["name"], mode):
            raise ValueError("report_source_association_mismatch")
        rows = validate_csv(content, device["name"], mode, expected)
        _, columns = find_header(rows, set(CSV_COLUMNS))
        measurements = [
            [number(cell(rows, i, columns[f"difference {a} (mm)"])) for a in "xyz"]
            for i in range(10, len(rows))
            if any(rows[i])
        ]
        maximum = [max(abs(r[a]) for r in measurements) for a in range(3)]
        from modules.ot3_pmi.monitor import pmi_monitor

        sessions = [
            dict(ip=m["ip"], session_id=c["session_id"])
            for m in pmi_monitor().store.public()["devices"]
            if m["spreadsheet_id"] == report["spreadsheet_id"]
            and m["report_sheet"] == device["name"]
            for c in m["channels"]
            if c["mode"] == mode and c["phase"] == stage and c["session_id"]
        ]
        identifier = uuid4().hex
        payload = dict(
            id=identifier,
            sessions=sessions,
            report_version=report_version(run),
            source=report["spreadsheet_id"],
            raw_sheet_id=run["source_sheet_id"],
            sheet_id=sheet_id,
            device=device["name"],
            stage=stage,
            mode=mode,
            target=run["source_sheet"],
            row=run["row"],
            expected=expected,
            max_abs=maximum,
            stalls=number(cell(rows, len(rows) - 1, columns["total stalls"])),
            previous_status=run["status"],
            previous_cycles=run["cycles"],
            filename=filename,
            rows=len(rows),
            owner=owner,
            digest=hashlib.sha256(content).hexdigest(),
            created=time.time(),
            error="",
        )
        with self.store.db() as db:
            db.execute(
                "INSERT INTO uploads(id,owner,target,status,updated,payload,content) VALUES (?,?,?,?,?,?,?)",
                (
                    identifier,
                    owner,
                    f"{report['spreadsheet_id']}:{run['source_sheet']}",
                    "review",
                    time.time(),
                    json.dumps(payload),
                    content,
                ),
            )
        return payload

    def recover(self, db):
        # A live worker renews its lease while Google/SSH calls are in progress.
        for row in db.execute(
            "SELECT * FROM uploads WHERE status='running' AND COALESCE(lease_until,0)<?",
            (time.time(),),
        ).fetchall():
            payload = json.loads(row["payload"])
            payload["error"] = "worker_interrupted_retry"
            db.execute(
                "UPDATE uploads SET status='failed',payload=? WHERE id=?",
                (json.dumps(payload), row["id"]),
            )

    def list(self, owner):
        with self.store.db() as db:
            self.recover(db)
            return [
                {**json.loads(r["payload"]), "status": r["status"]}
                for r in db.execute(
                    "SELECT * FROM uploads WHERE owner=? ORDER BY updated DESC LIMIT 100", (owner,)
                )
            ]

    def get(self, owner, identifier):
        with self.store.db() as db:
            self.recover(db)
            row = db.execute(
                "SELECT * FROM uploads WHERE id=? AND owner=?", (identifier, owner)
            ).fetchone()
        if not row:
            raise ValueError("upload_not_found")
        return {**json.loads(row["payload"]), "status": row["status"]}

    def commit(self, owner, identifier):
        with self.lock:
            with self.store.db() as db:
                db.execute("BEGIN IMMEDIATE")
                self.recover(db)
                row = db.execute(
                    "SELECT * FROM uploads WHERE id=? AND owner=?", (identifier, owner)
                ).fetchone()
                if not row:
                    raise ValueError("upload_not_found")
                if row["status"] in ("success", "running"):
                    return dict(id=identifier, status=row["status"])
                if db.execute(
                    "SELECT 1 FROM uploads WHERE target=? AND status='running'", (row["target"],)
                ).fetchone():
                    raise ValueError("upload_target_busy")
                db.execute(
                    "UPDATE uploads SET status='running',updated=?,lease_owner=?,lease_until=? WHERE id=?",
                    (time.time(), self.worker, time.time() + 120, identifier),
                )
            # Start the lease renewal before queuing so long earlier uploads do not expire queued jobs.
            self.executor.submit(self._write, identifier)
        return dict(id=identifier, status="running")

    def _write(self, identifier):
        with self.store.db() as db:
            row = db.execute("SELECT * FROM uploads WHERE id=?", (identifier,)).fetchone()
        payload = json.loads(row["payload"])
        try:
            if payload.get("direct"):
                self._write_direct(identifier, row, payload)
            else:
                self._write_reviewed(identifier, row, payload)
            service = self.reports()
            try:
                service.cache.invalidate(payload["source"])
            except Exception:
                logging.getLogger(__name__).exception("Could not invalidate PMI dashboard cache")
            payload["error"] = ""
            payload["finished"] = time.time()
            status = "success"
        except Exception as exc:
            status = "failed"
            payload["error"] = str(exc)
        with self.store.db() as db:
            changed = db.execute(
                "UPDATE uploads SET status=?,updated=?,payload=?,lease_until=NULL WHERE id=? AND lease_owner=? AND status='running'",
                (status, time.time(), json.dumps(payload), identifier, self.worker),
            )
        if not changed.rowcount:
            return
        try:
            workspace_store().event("ot3_pmi", "upload_" + status, payload)
            workspace_store().alert("ot3_pmi", identifier, "upload_failed", status == "failed", payload)
        except Exception:
            logging.getLogger(__name__).exception("Could not record upload operation history")

    def _write_reviewed(self, identifier, row, payload):
        service = self.reports()
        with service._lock:
            fresh = service._fetch(payload["source"])
        device = next(d for d in fresh["devices"] if d["sheet_id"] == payload["sheet_id"])
        run = next(
            r
            for r in device["runs"]
            if r["stage"] == payload["stage"] and r["mode"] == payload["mode"]
        )
        if (
            run["source_sheet_id"] != payload.get("raw_sheet_id", run["source_sheet_id"])
            or run["source_sheet"] != payload["target"]
            or run["row"] != payload["row"]
            or source_identity(run["source_sheet"])
            != (payload["stage"], payload["device"], payload["mode"])
        ):
            raise ValueError("report_target_changed_review_again")
        if not payload.get("write_started") and report_version(run) != payload.get(
            "report_version"
        ):
            raise ValueError("report_target_changed_review_again")
        if row["status"] != "running" or row["lease_owner"] != self.worker:
            raise ValueError("upload_lease_lost")
        from modules.ot3_pmi.monitor import pmi_monitor

        for machine in pmi_monitor().store.public()["devices"]:
            if (
                machine["spreadsheet_id"] == payload["source"]
                and machine["report_sheet"] == payload["device"]
            ):
                from modules.ot3_pmi.monitor import PmiReader

                channels = PmiReader(machine["ip"]).sample({}, time.time()).get("channels", {})
                channel = channels.get(payload["mode"], {})
                if channel.get("error") or channel.get("conflict"):
                    raise ValueError("machine_state_unverified")
                if channel.get("process_running"):
                    raise ValueError("test_process_still_running")
        if hashlib.sha256(row["content"]).hexdigest() != payload["digest"]:
            raise ValueError("reviewed_content_changed")
        rows = validate_csv(
            row["content"], payload["device"], payload["mode"], payload["expected"]
        )
        payload["write_started"] = True
        with self.store.db() as db:
            db.execute(
                "UPDATE uploads SET payload=? WHERE id=? AND lease_owner=? AND status='running'",
                (json.dumps(payload), identifier, self.worker),
            )
        driver = GoogleDriver(allow_interactive_auth=False)
        self._assert_lease(identifier)
        driver.replace_sheet_values(
            payload["source"],
            payload["target"],
            rows,
            on_progress=lambda *progress: self._assert_lease(identifier, *progress),
        )
        self._assert_lease(identifier)
        title = driver._quote_sheet_title(device["name"])
        driver.update_spreadsheet_values(
            payload["source"], {f"{title}!A{run['row']}": "Completed"}, retry_safe=True
        )

@lru_cache(maxsize=1)
def pmi_uploads():
    return PmiUploads()


def machine_files(ip, relative="", reference=None, *, stable=True):
    import stat
    from pathlib import PurePosixPath
    from modules.aging_validation.ot3_download import aging_ssh_client
    from modules.ot3_pmi.monitor import pmi_monitor

    if ip not in {r["ip"] for r in pmi_monitor().store.rows()}:
        raise ValueError("machine_not_configured")
    root = PurePosixPath("/data/testing_data/gantry-z-lifetime-test")
    path = PurePosixPath(relative)
    if path.is_absolute() or ".." in path.parts:
        raise ValueError("invalid_file_path")
    with aging_ssh_client(ip).connect() as (_, sftp):
        if reference is not None:
            target = root
            for part in path.parts:
                target = target / part
                if stat.S_ISLNK(sftp.lstat(str(target)).st_mode):
                    raise ValueError("symbolic_link_not_allowed")
            before = sftp.stat(str(target))
            if before.st_size > MAX_SIZE:
                raise ValueError("file_too_large")
            if stable and (before.st_size, before.st_mtime) != (
                reference["size"], reference["modified_at"]
            ):
                raise ValueError("file_changed_rescan")
            with sftp.open(str(target), "rb") as file:
                content = file.read(MAX_SIZE + 1)
            after = sftp.stat(str(target))
            if stable and (before.st_size, before.st_mtime) != (after.st_size, after.st_mtime):
                raise ValueError("file_changed_rescan")
            return content
        queue = [root]
        result = []
        count = 0
        while queue:
            directory = queue.pop(0)
            count += 1
            if count > 1000:
                raise ValueError("too_many_directories")
            for entry in sftp.listdir_attr(str(directory)):
                target = directory / entry.filename
                if stat.S_ISDIR(entry.st_mode):
                    queue.append(target)
                elif stat.S_ISREG(entry.st_mode) and entry.filename.endswith(".csv"):
                    result.append(
                        dict(
                            path=str(target.relative_to(root)),
                            size=entry.st_size,
                            modified_at=entry.st_mtime,
                        )
                    )
                    if len(result) > 1000:
                        raise ValueError("too_many_files")
        return sorted(result, key=lambda f: f["modified_at"], reverse=True)
