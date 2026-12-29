import hmac
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from httpx import AsyncClient

from api.routers import parallelism
from core.sqlite_store import SqliteDocumentStore
from modules import parallelism_registry as registry
from modules import parallelism_history as history


IP = "192.168.6.40"
BASE = f"/parallelism/{IP}/jobs"
PAYLOAD = {
    "test": "ch8_leveling_test", "robot_ip": "192.168.6.44", "robot_sn": "SIM",
    "operator_name": "Test", "device_id": "pi1", "simulated": True,
}


@pytest.fixture(autouse=True)
def temporary_registry(monkeypatch, tmp_path):
    monkeypatch.setattr(registry.config, "DATA_DIR", tmp_path)
    store = SqliteDocumentStore(tmp_path / "history.sqlite3")
    monkeypatch.setattr(parallelism.history, "get_document_collection", store.__getitem__)


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("PARALLELISM_NETWORK", "192.168.6.0/24")
    monkeypatch.setenv("PARALLELISM_CONTROLLERS", json.dumps({IP: "simulation-controller-key"}))
    monkeypatch.setattr(parallelism, "discover", lambda network: {IP, "192.168.6.41"})

    def controller(request):
        if request.url.path == "/health":
            assert "X-Device-Key" not in request.headers
            return httpx.Response(200, json={
                "service": "parallelism-automation", "ok": True, "simulated": True,
                "device_id": "pi1" if request.url.host == IP else "pi2", "capabilities": ["ch8_leveling_test"],
            })
        assert request.url.host == IP
        assert request.headers["X-Device-Key"] == "simulation-controller-key"
        if request.url.path.endswith("/run"):
            assert "device_id" not in json.loads(request.content)
            return httpx.Response(202, json={"job_id": "abc", "status": "queued"})
        return httpx.Response(200, json={"job_id": "abc", "status": "running"})

    monkeypatch.setattr(httpx, "AsyncClient", lambda **kwargs: AsyncClient(
        transport=httpx.MockTransport(controller), **kwargs,
    ))
    app = FastAPI()
    app.include_router(parallelism.router)
    app.dependency_overrides[parallelism.get_auth_service] = lambda: SimpleNamespace(
        store=SimpleNamespace(get_role_permissions=lambda: {"operator": ["product_line_tests"]}),
    )
    app.dependency_overrides[parallelism.require_platform_access] = lambda: SimpleNamespace(role="operator")
    return TestClient(app)


def test_discover_and_control(client):
    devices = client.get("/parallelism/devices")
    assert [item["configured"] for item in devices.json()] == [True, False]
    assert "simulation-controller-key" not in devices.text
    assert client.post(BASE, json=PAYLOAD).status_code == 202
    assert client.get(BASE + "/abc").json()["status"] == "running"
    assert client.post(BASE + "/abc/cancel").status_code == 200
    assert client.post(BASE + "/abc/confirm").status_code == 200


def test_only_registered_controllers_and_profiles(client):
    assert client.post("/parallelism/192.168.6.41/jobs", json=PAYLOAD).status_code == 403
    assert client.post(BASE, json=dict(PAYLOAD, test="shell")).status_code == 422
    assert client.post(BASE, json=dict(PAYLOAD, robot_ip="127.0.0.1")).status_code == 422
    assert client.post(BASE, json=dict(PAYLOAD, simulated=False)).status_code == 409
    assert client.post(BASE, json=dict(PAYLOAD, device_id="another-pi")).status_code == 409
    assert client.post(BASE + "/abc/other").status_code == 422
    assert client.get(BASE + "/bad%3Fid").status_code == 422
    client.app.dependency_overrides[parallelism.require_platform_access] = lambda: SimpleNamespace(role="guest")
    assert client.get("/parallelism/devices").status_code == 403


def test_unpaired_device_rename_and_duplicate_ids(client, monkeypatch):
    device_id = "pi-b827eb8be9b9"
    addresses = {"192.168.6.39": device_id, "192.168.6.41": device_id.upper(), IP: "pi2"}
    monkeypatch.setattr(parallelism, "discover", lambda network: set(addresses))

    def controller(request):
        assert request.url.path == "/health"
        return httpx.Response(200, json={
            "service": "parallelism-automation", "ok": True,
            "device_id": addresses[request.url.host], "capabilities": ["ch8_leveling_test"],
        })

    monkeypatch.setattr(httpx, "AsyncClient", lambda **kwargs: AsyncClient(
        transport=httpx.MockTransport(controller), **kwargs,
    ))
    url = "/parallelism/devices"
    devices = client.get(url).json()
    assert [item["ip"] for item in devices] == ["192.168.6.39", IP]
    assert devices[0]["can_rename"] and not devices[0]["configured"]
    for identifier, name in ((device_id, "Old"), (device_id.upper(), "8CH 工位")):
        assert client.put(url + "/alias", json={"device_id": identifier, "alias": name}).status_code == 200
    with registry.database() as connection:
        assert connection.execute("SELECT device_id, alias FROM controller_aliases").fetchall() == [(device_id, "8CH 工位")]
    assert client.put(url + "/alias", json={"device_id": "pi2", "alias": "8ch 工位"}).status_code == 409
    assert client.put(url + "/alias", json={"device_id": "missing", "alias": "New"}).status_code == 404
    assert client.put(url + "/alias", json={"device_id": " ", "alias": "New"}).status_code == 422
    assert client.post("/parallelism/192.168.6.39/jobs", json=dict(PAYLOAD, device_id=device_id)).status_code == 403
    del addresses["192.168.6.39"]
    assert client.get(url).json()[1]["alias"] == "8CH 工位"
    addresses[IP] = device_id
    addresses["192.168.6.38"] = device_id
    preferred, = client.get(url).json()
    assert preferred["ip"] == IP and preferred["configured"] and preferred["alias"] == "8CH 工位"
    assert client.put(url + "/alias", json={"device_id": device_id, "alias": ""}).status_code == 200
    assert client.get(url).json()[0]["alias"] is None


def test_registration_rename_move_and_proof(client, monkeypatch):
    key = "test-controller-secret"
    code = registry.register(key)
    other = registry.register("second-controller-secret")
    alias_path = f"/parallelism/devices/{code}/alias"
    assert client.put(alias_path, json={"alias": "  8CH 工位  "}).json() == {"alias": "8CH 工位"}
    assert client.put(alias_path, json={"alias": "a" * 41}).status_code == 422
    assert client.put(f"/parallelism/devices/{other}/alias", json={"alias": "8CH 工位"}).status_code == 409
    assert registry.register(key) == code
    assert (registry.config.DATA_DIR / "parallelism-controllers.sqlite3").stat().st_mode & 0o777 == 0o600
    monkeypatch.delenv("PARALLELISM_CONTROLLERS")
    address = IP
    monkeypatch.setattr(parallelism, "discover", lambda network: {address})
    trusted = True

    def controller(request):
        if request.url.path == "/health":
            assert "X-Device-Key" not in request.headers
            challenge = request.headers["X-Controller-Challenge"]
            message = f"parallelism-v1:{challenge}:pi1:1:{'b' * 32}".encode()
            return httpx.Response(200, json={
                "service": "parallelism-automation", "ok": True, "simulated": True,
                "device_id": "pi1", "capabilities": ["ch8_leveling_test"], "config_code": code,
                "nonce": "b" * 32,
                "proof": hmac.digest(key.encode(), message, "sha256").hex() if trusted else "fake",
            })
        assert trusted and request.url.host == address
        assert "X-Device-Key" not in request.headers
        nonce = request.headers["X-Controller-Nonce"]
        prefix = f"command-v1:{nonce}:POST:/api/v1/leveling/run:".encode()
        assert request.headers["X-Controller-Signature"] == hmac.digest(key.encode(), prefix + request.content, "sha256").hex()
        assert "config_code" not in json.loads(request.content)
        return httpx.Response(202, json={"job_id": "abc", "status": "queued"})

    monkeypatch.setattr(parallelism.httpx, "AsyncClient", lambda **kwargs: AsyncClient(
        transport=httpx.MockTransport(controller), **kwargs,
    ))
    for address in (IP, "192.168.6.55"):
        response = client.get("/parallelism/devices")
        assert key not in response.text and "proof" not in response.text
        device, = response.json()
        assert device["configured"] and device["can_rename"] and device["ip"] == address
        assert device["config_code"] == code and device["alias"] == "8CH 工位"
    path = f"/parallelism/{address}/jobs"
    assert client.post(path, json=dict(PAYLOAD, config_code=other)).status_code == 409
    assert client.post(path, json=dict(PAYLOAD, config_code=code)).status_code == 202
    trusted = False
    assert client.get("/parallelism/devices").json() == []
    assert client.post(path, json=dict(PAYLOAD, config_code=code)).status_code == 503
    assert client.put(alias_path, json={"alias": ""}).json() == {"alias": None}
    assert client.put("/parallelism/devices/unknown/alias", json={"alias": "Pi"}).status_code == 404
    client.app.dependency_overrides[parallelism.require_platform_access] = lambda: SimpleNamespace(role="guest")
    assert client.put(alias_path, json={"alias": "Pi"}).status_code == 403


@pytest.mark.parametrize("relative", [
    "FLXA3020250805002-leveling-report-2026-07-22.csv",
    "opentrons/Flex/FLXU3020260601004-leveling-report-2026-07-22.csv",
])
def test_history_replaces_same_robot_and_test_and_requires_all_sections(client, monkeypatch, relative):
    history.initialize()
    sample = Path(__file__).resolve().parents[3] / "csv-samples" / relative
    serial = sample.name.split("-")[0]
    csv_text = sample.read_bytes().decode("utf-8")
    upload = Mock(return_value="test-file")
    monkeypatch.setattr(history.GoogleDriver, "upload_csv", upload)
    request = parallelism.RunRequest(
        test="z_leveling_test", robot_ip="192.168.6.44", robot_sn=serial,
        operator_name="Test", device_id="pi1", simulated=True, config_code=None,
    )
    controller = {"ip": "192.168.6.39", "device_id": "pi1", "alias": "Station"}

    def finish(test, job, report):
        history.update("pi1", {"job_id": job, "status": "succeeded", "report_csv": report,
                              "result": {"passed": True, "measurements": [{}] * history.POINTS[test]}})

    for test in history.POINTS:
        history.start(controller, request.model_copy(update={"test": test}), {"job_id": test, "status": "queued"})
        item, = client.get("/parallelism/history?running=true").json()["items"]
        assert "report_csv" not in item and "result" not in item
        path = "/parallelism/history/" + item["id"]
        assert client.get(path).json()["upload_ready"] is False
        assert client.post(path + "/drive").status_code == 409
        finish(test, test, csv_text)
    upload.assert_not_called()
    assert client.get(path).json()["upload_ready"]
    assert client.get(path + "/csv?original=true").content == sample.read_bytes()
    assert client.post(path + "/drive").status_code == 200
    assert client.post(path + "/drive").status_code == 200
    assert upload.call_count == 1
    history.start(controller, request, {"job_id": "new", "status": "running"})
    finish(request.test, request.test, csv_text)
    assert client.get("/parallelism/history").json()["total"] == 4
    assert client.post(path + "/drive").status_code == 409
    finish(request.test, "new", csv_text.replace("29.934", "30.111"))
    report = client.get(path + "/csv").text
    assert "30.111" in report and report.count("TEST,z_leveling_test") == 1
    assert "0,overall-result,PASS" in report
    assert client.post(path + "/drive").status_code == 200
    assert upload.call_count == 2 and upload.call_args.args[-1] == "test-file"
    history.start(controller, request, {"job_id": "bad", "status": "queued"})
    finish(request.test, "bad", csv_text.replace("29.934", "nan"))
    assert not client.get(path).json()["upload_ready"]
    assert client.post(path + "/drive").status_code == 409
    assert upload.call_count == 2
    history.start(controller, request, {"job_id": "cancel", "status": "running"})
    history.update("pi1", {"job_id": "cancel", "status": "cancelled"})
    assert client.post(path + "/drive").status_code == 409
    history.start(controller, request.model_copy(update={"simulated": False}), {"job_id": "live", "status": "queued"})
    finish(request.test, "live", csv_text)
    assert client.post(path + "/drive").status_code == 409
    assert client.get("/parallelism/history").json()["total"] == 5
