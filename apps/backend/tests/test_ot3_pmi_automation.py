from __future__ import annotations

import copy
import csv
import hashlib
import io
import json
import stat
import time
from contextlib import contextmanager
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from modules.aging_validation.dashboard_cache import DashboardCache
from modules.aging_workspace.store import WorkspaceStore
from modules.ot3_pmi.automation import PmiAutomation
from modules.ot3_pmi.artifacts import ROOT, read_result_csv, scan_results, validate_result
from modules.ot3_pmi.reports import MODES, STAGES, PmiReports
from modules.ot3_pmi.uploads import PmiUploads, validate_csv
from test_ot3_pmi import Driver, SID
from test_aging_workspace import csv_bytes

RUN = "run-26-12-07-01-02-03-abcdef12"
IP = "192.168.6.244"


def manifest(content, mode=MODES[0], started=1010):
    return dict(
        schema_version=1,
        test_type="ot3_pmi",
        run_id=RUN,
        device="RL1",
        mode=mode,
        progress="1_4",
        phase=STAGES[0],
        target_cycles=3,
        completed_cycles=3,
        simulated=False,
        state="success",
        started_at=started,
        finished_at=1020,
        path=str(ROOT / RUN / f"gantry-z-lifetime-test_{RUN}_{mode}_robot-RL1_progress-1_4.csv"),
        sha256=hashlib.sha256(content).hexdigest(),
        size=len(content),
        exit_code=0,
    )


def high_csv():
    rows = list(csv.reader(io.StringIO(csv_bytes().decode())))
    rows[1][1] = MODES[1]
    rows[9].insert(2, "Pick Up Current (A)")
    for row in rows[10:]:
        row.insert(2, 0.75)
    out = io.StringIO()
    csv.writer(out).writerows(rows)
    return out.getvalue().encode()


def test_high_throughput_14_columns_validate_and_keep_current_column():
    rows = validate_csv(high_csv(), "RL1", MODES[1], 3)
    assert rows[9][2] == "Pick Up Current (A)" and len(rows[10]) == 14
    with pytest.raises(ValueError, match="csv_layout_mismatch"):
        validate_csv(
            high_csv().replace(b"Pick Up Current (A)", b"Other current"), "RL1", MODES[1], 3
        )


def test_duration_week_day_and_hour_rollovers_are_monotonic():
    content = csv_bytes().replace(b"00:00:00:00:53", b"00:06:23:59:59", 1)
    content = content.replace(b"00:00:00:00:53", b"01:00:00:00:00", 1)
    content = content.replace(b"00:00:00:00:53", b"01:00:00:00:01", 1)
    validate_csv(content, "RL1", MODES[0], 3)


@pytest.fixture
def environment(monkeypatch, tmp_path):
    now = [1000.0]
    content = csv_bytes()
    record = manifest(content)
    machine = dict(
        ip=IP,
        name="RL1",
        enabled=True,
        report_sheet="RL1",
        spreadsheet_id=SID,
        association_conflict=False,
        channels=[dict(mode=MODES[0], phase=STAGES[0], session_id=RUN)],
    )
    monitor = SimpleNamespace(store=SimpleNamespace(public=lambda: dict(devices=[machine])))
    operations = WorkspaceStore(tmp_path / "ops.sqlite3")
    monkeypatch.setattr("modules.ot3_pmi.automation.workspace_store", lambda: operations)
    monkeypatch.setattr("modules.ot3_pmi.uploads.workspace_store", lambda: operations)
    monkeypatch.setattr("modules.ot3_pmi.monitor.pmi_monitor", lambda: monitor)
    monkeypatch.setattr(
        "modules.ot3_pmi.monitor.PmiReader.sample",
        lambda *_: dict(channels={MODES[0]: dict(process_running=False)}),
    )

    class EmptyDriver(Driver):
        def read_spreadsheet_ranges(self, *args):
            rows = super().read_spreadsheet_ranges(*args)
            for values in rows:
                if len(values) > 19 and len(values[7]) > 4:
                    values[7][0] = "Pending"
                    values[7][4] = 0
            return rows

    reports = PmiReports(EmptyDriver(), DashboardCache(tmp_path / "cache.sqlite3"))
    uploads = PmiUploads(tmp_path / "uploads.sqlite3", service=reports)
    writes = []

    class Google:
        def __init__(self, **_):
            pass

        def replace_sheet_values(self, *args, **kwargs):
            writes.append(("raw", args))

        def _quote_sheet_title(self, value):
            return "'" + value + "'"

        def update_spreadsheet_values(self, *args, **kwargs):
            writes.append(("completed", args))

    monkeypatch.setattr("modules.ot3_pmi.uploads.GoogleDriver", Google)
    records = [record]
    service = PmiAutomation(
        tmp_path / "auto.sqlite3",
        monitor=monitor,
        uploads=uploads,
        scanner=lambda *_: copy.deepcopy(records),
        reader=lambda *_: content,
        clock=lambda: now[0],
        root=tmp_path / "artifacts",
    )
    yield SimpleNamespace(
        service=service,
        uploads=uploads,
        now=now,
        content=content,
        record=record,
        records=records,
        machine=machine,
        writes=writes,
        operations=operations,
    )
    service.stop()
    uploads._heartbeat_stop.set()
    uploads.executor.shutdown(wait=True)


def finish_job(env):
    deadline = time.monotonic() + 3
    while time.monotonic() < deadline:
        tasks = env.service.public()["tasks"]
        if tasks and tasks[0]["upload_id"]:
            row = env.uploads.get("alice", tasks[0]["upload_id"])
            if row["status"] != "running":
                return row
        time.sleep(0.01)
    pytest.fail("Upload did not finish")


def test_automatic_completion_to_verified_download_and_google_upload(environment):
    e = environment
    e.service.configure("alice", IP, True)
    e.now[0] = 1030
    e.service.tick()
    assert finish_job(e)["status"] == "success"
    e.now[0] += 11
    e.service.tick()
    task = e.service.public()["tasks"][0]
    assert task["state"] == "success" and len(e.writes) == 2
    assert e.writes[0][0] == "raw" and e.writes[1][0] == "completed"
    assert list(e.service.root.rglob("*.csv"))[0].read_bytes() == e.content
    # Duplicate scans and a scheduler restart must not create another upload.
    restored = PmiAutomation(
        e.service.store.path,
        monitor=e.service.monitor,
        uploads=e.uploads,
        scanner=e.service.scanner,
        reader=e.service.reader,
        clock=e.service.clock,
        root=e.service.root,
    )
    e.now[0] += 40
    restored.tick()
    assert len(e.uploads.list("alice")) == 1 and len(e.writes) == 2


@pytest.mark.parametrize(
    "change",
    [
        lambda r: r.update(started_at=990),
        lambda r: r.update(simulated=True),
        lambda r: r.update(state="running", completed_cycles=2, finished_at=None),
        lambda r: r.update(state="failed", exit_code=1),
    ],
)
def test_old_simulated_running_and_failed_runs_never_upload(environment, change):
    e = environment
    change(e.records[0])
    e.service.configure("alice", IP, True)
    e.now[0] = 1030
    e.service.tick()
    assert not e.writes
    if e.records[0]["state"] == "failed":
        assert e.service.public()["tasks"][0]["state"] == "failed"
    else:
        assert not e.service.public()["tasks"]


def test_device_mismatch_and_existing_completed_target_are_paused(environment, monkeypatch):
    e = environment
    e.records[0]["device"] = "RL2"
    e.service.configure("alice", IP, True)
    e.now[0] = 1030
    e.service.tick()
    assert e.service.public()["tasks"][0]["state"] == "paused" and not e.writes
    e.records[0]["device"] = "RL1"
    with e.service.store.db() as db:
        db.execute("DELETE FROM tasks")
    original = e.uploads.review

    def completed(*args, **kwargs):
        preview = original(*args, **kwargs)
        preview["previous_status"] = "completed"
        preview["previous_cycles"] = 12500
        return preview

    monkeypatch.setattr(e.uploads, "review", completed)
    e.now[0] += 180
    e.service.tick()
    task = e.service.public()["tasks"][0]
    assert task["state"] == "paused" and task["payload"]["error"] == "target_already_completed"
    assert not e.writes


def test_network_failure_retries_and_keeps_same_upload_identity(environment, monkeypatch):
    e = environment
    original = e.uploads._write
    count = [0]

    def fail_once(identifier):
        count[0] += 1
        if count[0] == 1:
            with e.uploads.store.db() as db:
                row = db.execute("SELECT * FROM uploads WHERE id=?", (identifier,)).fetchone()
                payload = json.loads(row["payload"])
                payload["error"] = "network_unavailable"
                db.execute(
                    "UPDATE uploads SET status='failed',payload=? WHERE id=?",
                    (json.dumps(payload), identifier),
                )
        else:
            original(identifier)

    monkeypatch.setattr(e.uploads, "_write", fail_once)
    e.service.configure("alice", IP, True)
    e.now[0] = 1030
    e.service.tick()
    first = finish_job(e)
    assert first["status"] == "failed"
    e.now[0] += 11
    e.service.tick()
    assert e.service.public()["tasks"][0]["state"] == "uploading"
    e.now[0] += 61
    e.service.tick()
    assert finish_job(e)["status"] == "success"
    e.now[0] += 11
    e.service.tick()
    assert e.service.public()["tasks"][0]["state"] == "success"
    assert len(e.uploads.list("alice")) == 1 and e.uploads.list("alice")[0]["id"] == first["id"]


def test_changed_report_association_never_redirects_a_discovered_run(environment):
    e = environment
    e.service.configure("alice", IP, True)
    e.machine["report_sheet"] = "RL2"
    e.now[0] = 1030
    e.service.tick()
    task = e.service.public()["tasks"][0]
    assert (
        task["state"] == "paused"
        and task["payload"]["error"] == "auto_policy_changed"
        and not e.writes
    )


def test_disabling_policy_prevents_discovery(environment):
    e = environment
    e.service.configure("alice", IP, True)
    e.service.configure("alice", IP, False)
    e.now[0] = 1030
    e.service.tick()
    assert not e.writes and not e.service.public()["tasks"]


class Sftp:
    def __init__(self, record, content):
        self.record = record
        self.content = content
        self.symlink = False

    def get_channel(self):
        return SimpleNamespace(settimeout=lambda *_: None)

    def lstat(self, path):
        if path == str(ROOT / "results") or path == str(ROOT / RUN):
            return SimpleNamespace(st_mode=stat.S_IFLNK if self.symlink else stat.S_IFDIR)
        content = json.dumps(self.record).encode() if path.endswith(".json") else self.content
        return SimpleNamespace(st_mode=stat.S_IFREG, st_size=len(content), st_mtime=1030)

    def listdir_attr(self, _):
        return [SimpleNamespace(filename=RUN + ".json", st_mtime=1030)]

    def open(self, path, _):
        return io.BytesIO(
            json.dumps(self.record).encode() if path.endswith(".json") else self.content
        )


def test_ssh_results_verify_checksum_and_refuse_symlinks(monkeypatch):
    content = csv_bytes()
    record = manifest(content)
    sftp = Sftp(record, content)

    @contextmanager
    def connect():
        yield None, sftp

    monkeypatch.setattr(
        "modules.ot3_pmi.artifacts.aging_ssh_client", lambda _: SimpleNamespace(connect=connect)
    )
    assert scan_results(IP, 1000) == [record]
    assert read_result_csv(IP, record) == content
    sftp.content = content.replace(b"0.001", b"0.002", 1)
    with pytest.raises(ValueError, match="remote_checksum_mismatch"):
        read_result_csv(IP, record)
    sftp.symlink = True
    with pytest.raises(ValueError, match="invalid_run_directory"):
        read_result_csv(IP, record)


@pytest.mark.parametrize(
    "change",
    [
        lambda r: r.update(path="/etc/passwd"),
        lambda r: r.update(completed_cycles=2),
        lambda r: r.update(exit_code=1),
        lambda r: r.update(phase=STAGES[1]),
        lambda r: r.update(simulated=True),
    ],
)
def test_result_manifest_validation_rejects_unsafe_or_incomplete_records(change):
    record = manifest(csv_bytes())
    change(record)
    with pytest.raises(ValueError):
        validate_result(record)


def test_automation_api_configuration_and_task_status(environment, monkeypatch):
    from api.routers import ot3_pmi
    from modules.auth.dependencies import require_platform_access

    e = environment
    monkeypatch.setattr("modules.ot3_pmi.automation.pmi_automation", lambda: e.service)
    monkeypatch.setattr(e.service, "start", lambda: None)
    app = FastAPI()
    app.include_router(ot3_pmi.router)
    app.dependency_overrides[require_platform_access] = lambda: SimpleNamespace(id="alice")
    client = TestClient(app)
    base = "/production/aging-validation/ot3-pmi/automation"
    assert client.put(base + "/machines/" + IP, json={"enabled": True}).status_code == 200
    assert client.get(base).json()["policies"][0]["enabled"]
    assert client.put(base + "/machines/192.168.6.1", json={"enabled": True}).status_code == 409


def test_per_run_upload_opt_out_is_respected(environment):
    e = environment
    e.records[0]["auto_upload"] = False
    e.service.configure("alice", IP, True)
    e.now[0] = 1030
    e.service.tick()
    assert not e.service.public()["tasks"] and not e.writes


def test_disabling_during_download_never_commits_to_google(environment):
    e = environment
    e.service.configure("alice", IP, True)

    def reader(*_):
        e.service.configure("alice", IP, False)
        return e.content

    e.service.reader = reader
    e.now[0] = 1030
    e.service.tick()
    assert e.service.public()["tasks"][0]["state"] == "paused"
    assert not e.writes


def test_retry_does_not_replace_a_target_completed_by_another_upload(environment, monkeypatch):
    e = environment

    def fail(identifier):
        with e.uploads.store.db() as db:
            row = db.execute("SELECT * FROM uploads WHERE id=?", (identifier,)).fetchone()
            payload = json.loads(row["payload"])
            payload.update(error="network_unavailable", write_started=True)
            db.execute(
                "UPDATE uploads SET status='failed',payload=? WHERE id=?",
                (json.dumps(payload), identifier),
            )

    monkeypatch.setattr(e.uploads, "_write", fail)
    e.service.configure("alice", IP, True)
    e.now[0] = 1030
    e.service.tick()
    finish_job(e)
    e.now[0] += 11
    e.service.tick()
    fresh = e.uploads.reports()._fetch(SID)
    fresh["devices"][0]["runs"][0].update(status="completed", cycles=3)
    monkeypatch.setattr(e.uploads.reports(), "_fetch", lambda _: fresh)
    e.now[0] += 61
    e.service.tick()
    task = e.service.public()["tasks"][0]
    assert (
        task["state"] == "paused"
        and task["payload"]["error"] == "target_already_completed"
        and not e.writes
    )


def test_monitor_parses_structured_result_and_completed_cycles():
    from modules.ot3_pmi.monitor import parse_log

    record = manifest(csv_bytes())
    state = parse_log({}, ("Gantry Result: " + json.dumps(record) + "\n").encode())
    assert state["session_id"] == RUN and state["completed"] and state["phase"] == STAGES[0]
    assert state["completed_cycles"] == 3
