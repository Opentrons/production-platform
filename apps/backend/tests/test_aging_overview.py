from copy import deepcopy

import pytest
from fastapi import Depends, FastAPI, HTTPException
from fastapi.testclient import TestClient

from modules.aging_validation.live_progress import LiveStore, empty_run
from modules.aging_workspace.overview import overview, project_devices
from modules.aging_workspace.sampling import SAMPLE_TTL
from modules.ot3_pmi.monitor import PmiStore
from modules.ot3_pmi.schedule import DURATION_SECONDS


def gripper(**changes):
    return dict(ip="192.168.6.66", name="GPL1", enabled=True,
                gripper_sn="GRP123", identity_confirmed=True, association_verified=True,
                identity_at=1000, sampled_at=1000, updated_at=1000,
                session_id="gripper-run", phase="1/8 Lifetime", status="running",
                current_cycle=10, target_cycles=20, estimate_at=990,
                remaining_seconds=300, estimate_source="observed", **changes)


def test_real_monitor_snapshots_keep_two_modes_on_one_machine_without_google(tmp_path):
    clock = [1_000_000]
    g = LiveStore(tmp_path / "gripper.sqlite3", clock=lambda: clock[0])
    g.configure("192.168.6.66", "GPL1")
    assert g.claim("192.168.6.66", "test")
    state = {**empty_run("gripper-run", "file"), "gripper_sn": "GRP123",
             "identity_at": clock[0], "sampled_at": clock[0], "progress_at": clock[0],
             "process_running": True, "process_id": "pid", "current_cycle": 10,
             "target_cycles": 19500, "cycle_observed_at": clock[0]}
    g.save("192.168.6.66", "test", state)

    p = PmiStore(tmp_path / "pmi.sqlite3", clock=lambda: clock[0])
    # No Google report association is required for displaying physical progress.
    p.configure_machine("192.168.6.244", "RL1", True, "", "")
    assert p.claim("192.168.6.244", "test")
    channels = {mode: dict(session_id=mode, phase="1/4 Lifetime", process_running=True,
                           updated_at=clock[0], started_at=clock[0] - 100,
                           current_cycle=12500, target_cycles=12500)
                for mode in DURATION_SECONDS}
    p.save("192.168.6.244", "test", dict(sampled_at=clock[0], channels=channels))
    providers = dict(gripper=g.public, ot3=p.public)
    first = overview(clock=lambda: clock[0], providers=providers)
    assert len(first["devices"]) == 2
    ot3 = next(d for d in first["devices"] if d["device_type"] == "ot3")
    assert len(ot3["tests"]) == 2
    for test in ot3["tests"]:
        assert test["status"] == "running", "The final cycle has started, not finished"
        assert test["estimated_end"] == clock[0] - 100 + DURATION_SECONDS[test["mode"]]
        assert test["estimate_source"] == "fixed"
        assert test["percent"] == 100
    before = next(d for d in first["devices"] if d["device_type"] == "gripper")["tests"][0]
    clock[0] += 30
    later = overview(clock=lambda: clock[0], providers=providers)
    after = next(d for d in later["devices"] if d["device_type"] == "gripper")["tests"][0]
    assert after["estimated_end"] == before["estimated_end"], "Refresh must not shift the estimate"


@pytest.mark.parametrize("status", ["stopped", "error", "identity_unknown", "conflict", "disabled", "finished"])
def test_nonrunning_gripper_never_exposes_active_estimate(status):
    raw = gripper()
    raw["status"] = status
    result = project_devices("gripper", dict(devices=[raw]), 1000)[0]["tests"][0]
    assert result["estimated_end"] is None
    assert result["finished_at"] is None, "Polling time is not actual test completion"


def test_stale_identity_unverified_and_overdue_are_not_fabricated_completion():
    raw = gripper()
    original = deepcopy(raw)
    projected = project_devices("gripper", dict(devices=[raw]), 1000)[0]["tests"][0]
    assert projected["estimated_end"] == 1290
    assert raw == original
    assert project_devices("gripper", dict(devices=[raw]), 1000 + SAMPLE_TTL + 1)[0]["tests"][0]["status"] == "offline"
    raw.update(identity_confirmed=False)
    assert project_devices("gripper", dict(devices=[raw]), 1000)[0]["tests"][0]["estimated_end"] is None
    raw.update(identity_confirmed=True, estimate_at=900, remaining_seconds=50)
    overdue = project_devices("gripper", dict(devices=[raw]), 1000)[0]["tests"][0]
    assert overdue["status"] == "running" and overdue["estimated_end"] == 950


def test_offline_gripper_keeps_anchored_estimate_without_claiming_completion():
    raw = gripper()
    raw.update(status='offline')
    for now in (1091, 2000, 10000):
        test = project_devices('gripper', dict(devices=[raw]), now)[0]['tests'][0]
        assert test['status'] == 'offline' and test['estimated_end'] == 1290
        assert test['estimate_source'] == 'observed' and test['finished_at'] is None


def test_completed_timestamp_and_its_source_are_preserved_in_overview():
    raw = gripper()
    raw.update(status='finished', finished_at=990, completion_time_source='log')
    done = project_devices('gripper', dict(devices=[raw]), 1000)[0]['tests'][0]
    assert done['finished_at'] == 990 and done['completion_time_source'] == 'log'
    assert done['estimated_end'] is None
    offline = project_devices('gripper', dict(devices=[raw]), 1000 + SAMPLE_TTL + 1)[0]['tests'][0]
    assert offline['status'] == 'offline' and offline['finished_at'] == 990


def test_ot3_speed_estimate_source_is_shared_with_progress_home():
    machine = dict(ip='192.168.6.244', name='RL1', channels=[dict(
        mode='low_throughput', status='running', session_id='run', sampled_at=1000,
        started_at=100, estimated_end=1200, estimate_source='observed',
        current_cycle=10, target_cycles=100)])
    test = project_devices('ot3', dict(devices=[machine]), 1000)[0]['tests'][0]
    assert test['estimated_end'] == 1200 and test['estimate_source'] == 'observed'


def test_missing_ot3_channel_is_hidden_but_empty_and_offline_devices_remain_visible():
    channel = dict(mode="low_throughput", status="running", session_id="run",
                   sampled_at=1000, current_cycle=1, target_cycles=10, estimated_end=1300)
    missing = dict(mode="high_throughput_1000", status="missing", sampled_at=1000)
    machine = dict(ip="192.168.6.244", name="RL1", channels=[channel, missing])
    result = project_devices("ot3", dict(devices=[machine]), 1000)[0]
    assert len(result["tests"]) == 1
    machine["association_conflict"] = True
    conflict = project_devices("ot3", dict(devices=[machine]), 1000)[0]["tests"][0]
    assert conflict["status"] == "conflict" and conflict["estimated_end"] is None
    machine.update(association_conflict=False, channels=[missing])
    assert project_devices("ot3", dict(devices=[machine]), 1000)[0]["tests"][0]["status"] == "idle"
    machine["channels"][0]["status"] = "offline"
    assert project_devices("ot3", dict(devices=[machine]), 1000)[0]["tests"][0]["status"] == "offline"
    machine["channels"][0].update(status="missing", session_id="previous-run")
    assert project_devices("ot3", dict(devices=[machine]), 1000)[0]["tests"][0]["status"] == "error"


def test_failed_source_is_isolated_and_no_remote_services_are_called():
    def fail():
        raise RuntimeError("unavailable")
    result = overview(clock=lambda: 1000, providers={
        "gripper": lambda: dict(devices=[gripper()]), "ot3": fail,
    })
    assert len(result["devices"]) == 1
    assert result["sources"]["gripper"]["available"]
    assert result["sources"]["ot3"] == dict(available=False, sampled_at=None, error="RuntimeError")


def test_overview_api_keeps_platform_auth_and_is_read_only(monkeypatch):
    from api.routers import aging_overview
    from modules.auth.dependencies import require_platform_access

    calls = []
    monkeypatch.setattr(aging_overview, "overview", lambda: calls.append(True) or dict(devices=[]))
    app = FastAPI()
    app.include_router(aging_overview.router, dependencies=[Depends(require_platform_access)])

    def denied():
        raise HTTPException(401)
    app.dependency_overrides[require_platform_access] = denied
    client = TestClient(app)
    path = "/production/aging-validation/overview"
    assert client.get(path).status_code == 401 and not calls
    app.dependency_overrides[require_platform_access] = lambda: object()
    assert client.get(path).json() == dict(devices=[])
    assert calls == [True]
    assert client.post(path).status_code == 405
