from __future__ import annotations

import csv
import io
import time
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from modules.aging_workspace.store import WorkspaceStore
from modules.ot3_pmi.monitor import PmiStore
from modules.ot3_pmi.reports import MODES, STAGES, parse_report, raw_trend
from modules.ot3_pmi.uploads import CSV_COLUMNS, PmiUploads, validate_csv
from test_ot3_pmi import Driver, SID, metadata, report_rows
from modules.ot3_pmi.reports import PmiReports
from modules.aging_validation.dashboard_cache import DashboardCache


@pytest.fixture(autouse=True)
def isolated_operations(monkeypatch, tmp_path):
    store = WorkspaceStore(tmp_path / "operations.sqlite3")
    monkeypatch.setattr("modules.aging_workspace.store.workspace_store", lambda: store)
    monkeypatch.setattr("modules.ot3_pmi.uploads.workspace_store", lambda: store)
    return store


def csv_bytes(cycles=3, *, device="RL1", mode=MODES[0]):
    rows = [["Robot Name", device], ["Test Configuration", mode]] + [[] for _ in range(7)]
    rows.append(CSV_COLUMNS)
    rows.extend(
        [
            [
                i,
                "00:00:00:00:53",
                0,
                0,
                0,
                0,
                0,
                0,
                "455 75 250",
                "455 75 250",
                0.001,
                -0.002,
                0.001,
            ]
            for i in range(1, cycles + 1)
        ]
    )
    output = io.StringIO()
    csv.writer(output).writerows(rows)
    return output.getvalue().encode()


def test_unknown_precision_never_passes_and_partial_is_not_running():
    sheets = {s["title"]: s for s in metadata()}
    rows = report_rows()
    rows[19][15] = "待判定 / Pending"
    report = parse_report(sheets["RL1"], rows, SID, sheets)
    assert report["precision"] is None and report["measured_tasks"] == 1
    assert report["status"] == "partial"
    assert any("precision_unconfirmed" in s for s in report["warnings"])
    rows[19][15] = "FAIL"
    assert parse_report(sheets["RL1"], rows, SID, sheets)["precision"] == "FAIL"


def test_eta_stays_fixed_between_polls_and_waiting_uses_cycle_duration(tmp_path):
    now = [1000]
    store = PmiStore(tmp_path / "pmi.sqlite3", clock=lambda: now[0])
    store.configure_machine("192.168.6.244", "RL1", True, "RL1", SID)
    store.claim("192.168.6.244", "worker")
    state = dict(
        sampled_at=1000,
        channels={
            MODES[0]: dict(
                session_id="run",
                process_running=True,
                current_cycle=10,
                target_cycles=20,
                updated_at=1000,
                history=[dict(at=400, cycle=9), dict(at=1000, cycle=10)],
            )
        },
    )
    store.save("192.168.6.244", "worker", state)
    a = store.public()["devices"][0]["channels"][0]
    now[0] = 1030
    b = store.public()["devices"][0]["channels"][0]
    assert a["estimated_end"] == b["estimated_end"]
    assert b["remaining_seconds"] == a["remaining_seconds"] - 30
    now[0] = 1150
    state["sampled_at"] = 1150
    store.save("192.168.6.244", "worker", state)
    assert store.public()["devices"][0]["channels"][0]["status"] == "running"
    now[0] = 2801
    state["sampled_at"] = 2801
    store.save("192.168.6.244", "worker", state)
    assert store.public()["devices"][0]["channels"][0]["status"] == "waiting"


def test_peak_sampling_and_anomalies_keep_exact_source_rows():
    rows = [
        ["Cycle", "Difference X (mm)", "Difference Y (mm)", "Difference Z (mm)", "Cycle Stalls"]
    ] + [[i, 0, 0, 0, 0] for i in range(1, 10001)]
    rows[2345][1] = 0.6
    rows[6789][4] = 1
    data = raw_trend(MODES[0], rows, 0.05, 0.01)
    assert any(p["cycle"] == 2345 and p["row"] == 2346 for p in data["points"])
    assert {p["cycle"] for p in data["anomalies"]} == {2345, 6789}
    assert len(data["points"]) < 400 and data["count"] == 10000


def test_alert_dedup_user_acknowledgement_recovery_and_recurrence(tmp_path):
    now = [1000]
    store = WorkspaceStore(tmp_path / "events.sqlite3", clock=lambda: now[0])
    payload = {"device": "RL1"}
    for _ in range(3):
        store.alert("ot3_pmi", "RL1", "offline", True, payload)
    first = store.read("alice")["alerts"][0]
    assert len(store.read("alice")["alerts"]) == 1
    store.acknowledge(first["id"], "alice")
    assert store.read("alice")["alerts"][0]["acknowledged"]
    assert not store.read("bob")["alerts"][0]["acknowledged"]
    store.alert("ot3_pmi", "RL1", "offline", False, payload)
    assert not store.read("alice")["alerts"][0]["active"]
    now[0] += 1
    store.alert("ot3_pmi", "RL1", "offline", True, payload)
    active = next(a for a in store.read("alice")["alerts"] if a["active"])
    assert active["id"] != first["id"] and not active["acknowledged"]


def test_batch_restart_preserves_snapshot_and_does_not_repeat_status_events(tmp_path):
    now = [1000]
    store = WorkspaceStore(tmp_path / "batch.sqlite3", clock=lambda: now[0])
    device = dict(
        ip="192.168.6.244",
        name="RL1",
        spreadsheet_id=SID,
        channels=[
            dict(
                mode=MODES[0],
                session_id="old",
                phase=STAGES[0],
                status="running",
                current_cycle=11,
                target_cycles=20,
            )
        ],
    )
    store.observe("ot3_pmi", [device])
    store.observe("ot3_pmi", [device])
    assert len(store.read("a")["events"]) == 1
    now[0] += 30
    device["channels"][0].update(session_id="new", current_cycle=1)
    store.observe("ot3_pmi", [device])
    batches = store.read("a")["batches"]
    assert len(batches) == 2
    old = next(b for b in batches if b["id"].endswith(":old"))
    assert old["ended"] and old["payload"]["current_cycle"] == 11


@pytest.mark.parametrize(
    "change,error",
    [
        (lambda rows: rows[0].__setitem__(1, "RL2"), "csv_device_or_mode_mismatch"),
        (lambda rows: rows[-1].__setitem__(0, "2"), "csv_incomplete_or_duplicate_cycles"),
        (lambda rows: rows[-1].__setitem__(10, "NaN"), "csv_invalid_row"),
        (lambda rows: rows[-1].__setitem__(7, "1"), "csv_stall_count_mismatch"),
        (lambda rows: rows[9].__setitem__(1, "other"), "csv_layout_mismatch"),
    ],
)
def test_csv_validation_rejects_wrong_device_bad_cycles_nonfinite_and_layout(change, error):
    rows = list(csv.reader(io.StringIO(csv_bytes().decode())))
    change(rows)
    output = io.StringIO()
    csv.writer(output).writerows(rows)
    with pytest.raises(ValueError, match=error):
        validate_csv(output.getvalue().encode(), "RL1", MODES[0], 3)


@pytest.fixture
def upload_service(monkeypatch, tmp_path):
    reports = PmiReports(Driver(), DashboardCache(tmp_path / "cache.sqlite3"))
    uploads = PmiUploads(tmp_path / "uploads.sqlite3", service=reports)
    monkeypatch.setattr(
        "modules.ot3_pmi.monitor.pmi_monitor",
        lambda: SimpleNamespace(store=SimpleNamespace(public=lambda: dict(devices=[]))),
    )
    writes = []

    class Google:
        def __init__(self, **_):
            pass

        def replace_sheet_values(self, *args, **kwargs):
            writes.append(("raw", args))

        def _quote_sheet_title(self, name):
            return "'" + name + "'"

        def update_spreadsheet_values(self, *args, **kwargs):
            writes.append(("status", args))

    monkeypatch.setattr("modules.ot3_pmi.uploads.GoogleDriver", Google)
    yield uploads, writes
    uploads._heartbeat_stop.set()
    uploads.executor.shutdown(wait=True)


def reviewed(uploads):
    return uploads.review("alice", SID, 1001, STAGES[0], MODES[0], 3, csv_bytes(), "run.csv")


def wait_job(uploads, identifier):
    deadline = time.monotonic() + 3
    while time.monotonic() < deadline:
        job = next(j for j in uploads.list("alice") if j["id"] == identifier)
        if job["status"] != "running":
            return job
        time.sleep(0.01)
    pytest.fail("Upload did not finish")


def test_review_never_writes_commit_uses_frozen_content_and_completed_is_last(upload_service):
    uploads, writes = upload_service
    preview = reviewed(uploads)
    assert writes == [] and preview["max_abs"] == [0.001, 0.002, 0.001]
    with pytest.raises(ValueError, match="upload_not_found"):
        uploads.commit("bob", preview["id"])
    uploads.commit("alice", preview["id"])
    assert wait_job(uploads, preview["id"])["status"] == "success"
    assert [w[0] for w in writes] == ["raw", "status"]
    assert writes[1][1][1] == {"'RL1'!A8": "Completed"}
    uploads.commit("alice", preview["id"])
    assert len(writes) == 2


def test_upload_failure_is_persisted_and_retry_succeeds(upload_service, monkeypatch):
    uploads, writes = upload_service
    original = __import__("modules.ot3_pmi.uploads", fromlist=["GoogleDriver"]).GoogleDriver

    class Failing(original):
        def update_spreadsheet_values(self, *args, **kwargs):
            raise RuntimeError("network_lost")

    monkeypatch.setattr("modules.ot3_pmi.uploads.GoogleDriver", Failing)
    identifier = reviewed(uploads)["id"]
    uploads.commit("alice", identifier)
    assert wait_job(uploads, identifier)["error"] == "network_lost"
    monkeypatch.setattr("modules.ot3_pmi.uploads.GoogleDriver", original)
    uploads.commit("alice", identifier)
    assert wait_job(uploads, identifier)["status"] == "success"
    assert [w[0] for w in writes] == ["raw", "raw", "status"]


def test_upload_rejects_remapped_target_and_live_process(upload_service, monkeypatch):
    uploads, writes = upload_service
    identifier = reviewed(uploads)["id"]
    monkeypatch.setattr(
        "modules.ot3_pmi.monitor.pmi_monitor",
        lambda: SimpleNamespace(
            store=SimpleNamespace(
                public=lambda: dict(
                    devices=[dict(ip="192.168.6.244", spreadsheet_id=SID, report_sheet="RL1")]
                )
            )
        ),
    )
    monkeypatch.setattr(
        "modules.ot3_pmi.monitor.PmiReader.sample",
        lambda *_: dict(channels={MODES[0]: dict(process_running=True)}),
    )
    uploads.commit("alice", identifier)
    assert wait_job(uploads, identifier)["error"] == "test_process_still_running" and not writes
    fresh = uploads.reports()._fetch(SID)
    fresh["devices"][0]["runs"][0]["row"] = 100
    monkeypatch.setattr(uploads.reports(), "_fetch", lambda _: fresh)
    uploads.commit("alice", identifier)
    assert (
        wait_job(uploads, identifier)["error"] == "report_target_changed_review_again"
        and not writes
    )


def test_cross_worker_lease_preserves_running_jobs_and_blocks_same_target(
    upload_service, monkeypatch
):
    uploads, _ = upload_service
    identifiers = [reviewed(uploads)["id"], reviewed(uploads)["id"]]
    monkeypatch.setattr(uploads.executor, "submit", lambda *_: None)
    uploads.commit("alice", identifiers[0])
    other = PmiUploads(uploads.store.path, uploads.reports())
    try:
        assert (
            other.list("alice")[1]["status"] == "running"
            or next(j for j in other.list("alice") if j["id"] == identifiers[0])["status"]
            == "running"
        )
        with pytest.raises(ValueError, match="upload_target_busy"):
            other.commit("alice", identifiers[1])
        with uploads.store.db() as db:
            db.execute("UPDATE uploads SET lease_until=0 WHERE id=?", (identifiers[0],))
        assert (
            next(j for j in other.list("alice") if j["id"] == identifiers[0])["error"]
            == "worker_interrupted_retry"
        )
    finally:
        other._heartbeat_stop.set()
        other.executor.shutdown(wait=True)


def test_shared_source_config_is_typed_and_persisted(monkeypatch, tmp_path):
    from api.routers import aging_workspace
    from modules.auth.dependencies import require_platform_access

    store = WorkspaceStore(tmp_path / "shared.sqlite3")
    monkeypatch.setattr(aging_workspace, "workspace_store", lambda: store)
    app = FastAPI()
    app.include_router(aging_workspace.router)
    app.dependency_overrides[require_platform_access] = lambda: SimpleNamespace(id="alice")
    client = TestClient(app)
    base = "/production/aging-validation/workspace/config"
    assert client.put(base + "/ot3_pmi", json={"source": SID}).status_code == 200
    assert client.get(base + "/ot3_pmi").json()["source"] == SID
    assert client.get(base + "/gripper").json()["source"] != SID
    assert (
        client.put(
            base + "/gripper", json={"source": "https://example.com/bad-sheet-id"}
        ).status_code
        == 422
    )
    assert client.get(base + "/other").status_code == 422
    assert WorkspaceStore(store.path).source("ot3_pmi", "fallback") == SID


def test_pmi_upload_api_multipart_preview_and_ownership(upload_service, monkeypatch):
    from api.routers import ot3_pmi
    from modules.auth.dependencies import require_platform_access

    uploads, writes = upload_service
    monkeypatch.setattr("modules.ot3_pmi.uploads.pmi_uploads", lambda: uploads)
    app = FastAPI()
    app.include_router(ot3_pmi.router)
    app.dependency_overrides[require_platform_access] = lambda: SimpleNamespace(id="alice")
    client = TestClient(app)
    base = "/production/aging-validation/ot3-pmi"
    response = client.post(
        base + "/uploads/review",
        data=dict(source=SID, sheet_id=1001, stage=STAGES[0], mode=MODES[0], expected=3),
        files={"file": ("run.csv", csv_bytes(), "text/csv")},
    )
    assert response.status_code == 200 and not writes
    identifier = response.json()["id"]
    assert client.get(base + "/uploads").json()[0]["status"] == "review"
    assert client.post(base + f"/uploads/{identifier}/commit").status_code == 200
    assert wait_job(uploads, identifier)["status"] == "success"
    app.dependency_overrides[require_platform_access] = lambda: SimpleNamespace(id="bob")
    assert client.get(base + "/uploads").json() == []
    assert client.post(base + f"/uploads/{identifier}/commit").status_code == 409


def test_removing_monitor_resolves_alerts_and_closes_batch(tmp_path):
    store = WorkspaceStore(tmp_path / "removed.sqlite3")
    store.observe("gripper", [dict(ip="192.168.6.244", session_id="run", status="offline")])
    assert store.read("a")["alerts"][0]["active"]
    store.forget("gripper", "192.168.6.244")
    assert not store.read("a")["alerts"][0]["active"]
    assert store.read("a")["batches"][0]["ended"]


def test_csv_invalid_time_is_rejected():
    content = csv_bytes().replace(b"00:00:00:00:53", b"not-a-duration")
    with pytest.raises(ValueError, match="csv_invalid_time"):
        validate_csv(content, "RL1", MODES[0], 3)


def test_report_data_changed_after_preview_requires_a_new_review(upload_service, monkeypatch):
    uploads, writes = upload_service
    identifier = reviewed(uploads)["id"]
    fresh = uploads.reports()._fetch(SID)
    fresh["devices"][0]["runs"][0]["cycles"] = 13000
    monkeypatch.setattr(uploads.reports(), "_fetch", lambda _: fresh)
    uploads.commit("alice", identifier)
    assert wait_job(uploads, identifier)["error"] == "report_target_changed_review_again"
    assert not writes
