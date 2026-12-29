import hashlib
import hmac
import time
from pathlib import Path
from threading import Event

import pytest
from fastapi.testclient import TestClient

from raspberry_pi import server


@pytest.fixture
def client(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PARALLELISM_API_KEY", "simulation-key-only")
    monkeypatch.setenv("PARALLELISM_NETWORK", "192.168.6.0/24")
    return TestClient(server.create_app(simulate=True), headers={"X-Device-Key": "simulation-key-only"})


RUN = "/api/v1/leveling/run"
BODY = {"robot_ip": "192.168.6.50", "robot_sn": "SIM", "test": "ch8_leveling_test"}


def finish(client, url):
    for _ in range(100):
        state = client.get(url).json()
        if state["status"] not in server.ACTIVE:
            return state
        time.sleep(0.03)
    pytest.fail("Job did not finish")


@pytest.mark.parametrize("test", server.PROFILES)
def test_simulated_run(client, test):
    response = client.post(RUN, json=dict(BODY, test=test, max_attempts=1))
    assert response.status_code == 202
    state = finish(client, "/api/v1/leveling/jobs/" + response.json()["job_id"])
    assert state["status"] == "succeeded"
    assert state["result"]["passed"] is True
    assert f"TEST,{test}," in state["report_csv"]
    assert state["report_csv"].encode() == next(Path("simulation/testing_data").glob("*.csv")).read_bytes()
    assert len(state["result"]["measurements"]) == server.PROFILES[test]
    assert state["result"]["logs"]
    assert client.get("/health").json()["simulated"] is True


def test_reject_bad_requests(client):
    assert client.post(RUN, json=BODY, headers={"X-Device-Key": "wrong"}).status_code == 403
    for update in ({"test": "all"}, {"max_attempts": 5}, {"robot_ip": "127.0.0.1"}, {"simulate": False}):
        assert client.post(RUN, json={**BODY, **update}).status_code == 422


def test_controller_code_survives_restart_and_proves_identity(client):
    key = b"simulation-key-only"
    challenge = "a" * 32
    info = client.get("/health", headers={"X-Controller-Challenge": challenge}).json()
    code = "PI-" + hashlib.sha256(key).hexdigest()[:16].upper()
    assert info["config_code"] == code
    message = f"parallelism-v1:{challenge}:{info['device_id']}:1:{info['nonce']}".encode()
    assert info["proof"] == hmac.digest(key, message, "sha256").hex()
    restarted = TestClient(server.create_app(simulate=True)).get("/health")
    assert key not in restarted.content and "proof" not in restarted.json()
    assert restarted.json()["config_code"] == code
    assert client.get("/health", headers={"X-Controller-Challenge": "bad"}).status_code == 422


def test_signed_command_cannot_be_replayed(client):
    del client.headers["X-Device-Key"]
    response = client.get("/health", headers={"X-Controller-Challenge": "b" * 32})
    nonce = response.json()["nonce"]
    path = "/api/v1/leveling/jobs/unknown"
    prefix = f"command-v1:{nonce}:GET:{path}:".encode()
    headers = {"X-Controller-Nonce": nonce, "X-Controller-Signature": hmac.digest(
        b"simulation-key-only", prefix, "sha256").hex()}
    assert client.get(path, headers=headers).status_code == 404
    assert client.get(path, headers=headers).status_code == 403


def test_adjustment_and_cancellation(client, monkeypatch):
    ready = Event()
    release = Event()
    jobs = []

    async def pause(*args, job):
        jobs.append(job)
        job.adjust(0.04)
        ready.set()
        release.wait(5)
        job.check()

    monkeypatch.setattr(server, "run_test", pause)
    job_id = client.post(RUN, json=dict(BODY, test="z_leveling_test")).json()["job_id"]
    path = "/api/v1/leveling/jobs/" + job_id
    try:
        assert ready.wait(2)
        assert client.post(RUN, json=BODY).status_code == 409
        assert client.post(path + "/confirm").status_code == 409
        jobs[0].adjust(0.02)
        assert client.post(path + "/confirm").status_code == 200
        assert jobs[0].adjust(0.02)
        assert client.post(path + "/cancel").json()["status"] == "cancelling"
    finally:
        release.set()
    assert finish(client, path)["status"] == "cancelled"


def test_pause_and_resume_at_controller_checkpoint(client, monkeypatch):
    ready = Event()
    release = Event()

    async def pauseable(*args, job):
        ready.set()
        job.check()
        release.wait(5)
        job.check()

    monkeypatch.setattr(server, "run_test", pauseable)
    response = client.post(RUN, json=dict(BODY, test="ch8_leveling_test"))
    job_id = response.json()["job_id"]
    path = "/api/v1/leveling/jobs/" + job_id
    assert ready.wait(2)
    paused = client.post(path + "/pause")
    assert paused.status_code == 200
    assert paused.json()["status"] == "paused"
    resumed = client.post(path + "/resume")
    assert resumed.status_code == 200
    assert resumed.json()["status"] == "running"
    release.set()
    try:
        assert finish(client, path)["status"] == "failed"
    finally:
        release.set()


def test_complete_measurements_are_reported_as_fail_not_execution_error(client, monkeypatch):
    async def completed_but_failing(*args, job):
        job.result["measurements"] = [{"pass": False}] * server.PROFILES["ch8_leveling_test"]
        raise RuntimeError("cleanup failed after report completion")

    monkeypatch.setattr(server, "run_test", completed_but_failing)
    response = client.post(RUN, json=dict(BODY, test="ch8_leveling_test"))
    state = finish(client, "/api/v1/leveling/jobs/" + response.json()["job_id"])
    assert state["status"] == "succeeded"
    assert state["result"]["passed"] is False
    assert state["error"] == ""
