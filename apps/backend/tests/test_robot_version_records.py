from __future__ import annotations

from pathlib import Path

import mongomock
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from api.routers import robots
from core import runtime_mode
from core.sqlite_store import SqliteDocumentStore
import core.config as setting
from modules.duro.models import DuroVersionCatalogResponse, DuroVersionComponent, DuroVersionGroup
from modules.robots import version_records
from modules.robots.api_client.client import OpentronsApiError


@pytest.mark.parametrize("status", [None, 409, 423, 429, 502, 503, 504])
def test_http_failure_offers_ssh_without_saving(monkeypatch, status):
    class BusyClient:
        def get_health(self):
            raise OpentronsApiError("busy", status_code=status)

        def get_instruments(self):
            return {"data": [{"instrumentType": "gripper", "serialNumber": "GRPV1"}]}

    monkeypatch.setattr(version_records, "_http_client", lambda *args: BusyClient())
    monkeypatch.setattr(version_records, "read_version_snapshot", lambda *args, **kwargs: pytest.fail("unexpected SSH"))
    monkeypatch.setattr(version_records, "_get_collection", lambda: pytest.fail("unexpected save"))
    app = FastAPI()
    app.include_router(robots.router)
    client = TestClient(app)
    for response in (
        client.get("/robots/192.168.6.1/versions/current"),
        client.post("/robots/version-records", json={
            "ip": "192.168.6.1", "product_type": "gripper", "test_name": "2. QC PROTOCOL", "queried_by": "Alice",
        }),
    ):
        assert response.status_code == 502
        assert response.json()["detail"]["code"] == "robot_http_unavailable"


@pytest.mark.parametrize(
    ("product_type", "name", "prefix", "firmware"),
    [
        ("robot", None, "FLXA", "67"),
        ("pipette_single_channel", "p1000_single", "P1KSV35", "72"),
        ("pipette_8_channels", "p50_multi", "P50MV35", "72"),
        ("pipette_96_channels_200ul", "p200_96", "P2HHV35", "72"),
        ("pipette_96_channels_1000ul", "p1000_96", "P1KHV35", "72"),
        ("gripper", "gripper", "GRPV35", "73"),
    ],
)
def test_ssh_capture_uses_matching_barcode_and_node(monkeypatch, product_type, name, prefix, firmware):
    collection = mongomock.MongoClient().db.versions
    monkeypatch.setattr(version_records, "_get_collection", lambda: collection)
    monkeypatch.setattr(version_records, "_resolve_test_commit_id", lambda ref: None)
    monkeypatch.setattr(version_records, "_http_client", lambda *args: pytest.fail("unexpected HTTP"))
    snapshot = {
        "api_version": "8.8.0", "test_version": "version: test_4_g12345678-tag", "barcode": "FLXA123",
        "nodes": {
            "gantry_x": {"current_fw_version": 67},
            "pipette_left": {"current_fw_version": 71},
            "pipette_right": {"current_fw_version": 72},
            "gripper": {"current_fw_version": 73},
        },
        "tools": [{"name": name, "model": "3.5", "serial": "123",
                   "mount": "gripper" if name == "gripper" else "right"}],
    }
    monkeypatch.setattr(version_records, "read_version_snapshot", lambda *args, **kwargs: snapshot)
    app = FastAPI()
    app.include_router(robots.router)
    client = TestClient(app)
    product = next(item for item in version_records.PRODUCTS if item["key"] == product_type)
    payload = {
        "ip": "192.168.6.1", "product_type": product_type, "test_name": product["test_names"][1 if product_type == "robot" else 0],
        "queried_by": "Alice", "use_ssh": True, "duro_parent_id": "parent", "duro_product_id": "product",
    }
    response = client.post("/robots/version-records", json=payload)
    assert response.status_code == 200
    entry = response.json()["test"]
    assert entry["sn"] == prefix + "123"
    assert entry["robot"]["api_version"] == "8.8.0"
    assert entry["test_version"] == "test_4_g12345678-tag"
    assert entry["duro_parent_id"] == "parent"
    if product_type == "robot":
        assert entry["subsystems"][0]["firmware_version"] == firmware
        assert entry["subsystems"][-1]["firmware_version"] == "N/A"
    else:
        assert entry["instrument"]["firmware_version"] == firmware
        assert "subsystems" not in entry
    assert collection.count_documents({}) == 1


def test_ssh_missing_barcode_and_missing_instrument_firmware(monkeypatch):
    snapshot = {
        "api_version": "8.8.0", "test_version": "N/A", "barcode": "FLXA123",
        "nodes": {"gantry_x": {"current_fw_version": 67}},
        "tools": [{"name": "gripper", "model": "1.3", "mount": "gripper", "serial": "unknown"}],
    }
    monkeypatch.setattr(version_records, "read_version_snapshot", lambda *args, **kwargs: snapshot)
    monkeypatch.setattr(version_records, "_PENDING_CAPTURES", {})
    monkeypatch.setattr(version_records, "_get_collection", lambda: pytest.fail("unexpected save"))
    payload = dict(ip="192.168.6.1", port=31950, product_type="gripper", test_name="2. QC PROTOCOL", use_ssh=True)
    with pytest.raises(RuntimeError, match="gripper"):
        version_records.capture_version(**payload)
    snapshot["nodes"]["gripper"] = {"current_fw_version": 73}
    assert version_records.capture_version(**payload)["requires_barcode"]


def test_capture_api_round_trip_with_duro_selection(tmp_path, monkeypatch):
    collection = SqliteDocumentStore(tmp_path / "capture.sqlite3")["versions"]
    monkeypatch.setattr(version_records, "_get_collection", lambda: collection)
    calls = []

    def collect(ip, port, product_type, **kwargs):
        calls.append((ip, port, product_type))
        return {"barcode": "P50S123", "test_version": "N/A", "instrument": {"firmware_version": "72"}}

    monkeypatch.setattr(version_records, "_collect_versions", collect)
    app = FastAPI()
    app.include_router(robots.router)
    client = TestClient(app)
    payload = {
        "product_type": "pipette_single_channel",
        "test_name": "1. CURRENT & SPEED TEST",
        "ip": "192.168.6.20",
        "queried_by": " Alice ",
        "duro_product_id": "product",
        "duro_parent_id": "parent",
    }
    for change in ({"ip": "192.168.6.256"}, {"queried_by": " "}, {"duro_parent_id": None}):
        assert client.post("/robots/version-records", json={**payload, **change}).status_code == 422
    assert not calls
    result = client.post("/robots/version-records", json=payload)
    assert result.status_code == 200
    assert calls == [("192.168.6.20", 31950, "pipette_single_channel")]
    saved = client.get("/robots/version-history").json()["records"][0]
    assert saved == result.json()["record"]
    assert saved["queried_by"] == "Alice"
    assert saved["tests"]["test1"]["duro_product_id"] == "product"
    assert saved["tests"]["test1"]["duro_parent_id"] == "parent"


@pytest.mark.parametrize(
    ("product_type", "model", "channels", "max_volume"),
    [
        ("pipette_single_channel", "p50_single_flex", 1, 50),
        ("pipette_8_channels", "p1000_multi_flex", 8, 1000),
        ("pipette_96_channels_200ul", "p200_96", 96, 200),
        ("pipette_96_channels_1000ul", "p1000_96", 96, 1000),
        ("gripper", "gripperV1", None, None),
    ],
)
@pytest.mark.parametrize("firmware", ["72", None])
def test_instrument_capture_uses_its_own_firmware(
    tmp_path: Path, monkeypatch, product_type, model, channels, max_volume, firmware
) -> None:
    class FakeClient:
        def get_health(self):
            return {"name": "Flex", "api_version": "9.1.1", "fw_version": "69"}

        def get_instruments(self):
            return {
                "data": [
                    {
                        "instrumentType": "gripper" if product_type == "gripper" else "pipette",
                        "instrumentName": model,
                        "instrumentModel": model,
                        "serialNumber": "INSTRUMENT-001",
                        "firmwareVersion": firmware,
                        "data": {"channels": channels, "max_volume": max_volume},
                    }
                ]
            }

    collection = SqliteDocumentStore(tmp_path / "versions.sqlite3")["versions"]
    monkeypatch.setattr(version_records, "_get_collection", lambda: collection)
    monkeypatch.setattr(version_records, "_http_client", lambda ip, port: FakeClient())
    monkeypatch.setattr(version_records, "_read_test_version", lambda ip: "N/A")
    product = next(item for item in version_records.PRODUCTS if item["key"] == product_type)

    result = version_records.capture_version(
        ip="192.168.0.123",
        port=31950,
        product_type=product_type,
        test_name=product["test_names"][0],
    )

    expected = firmware or "N/A"
    assert result["test"]["sn"] == "INSTRUMENT-001"
    assert result["test"]["instrument"]["firmware_version"] == expected
    assert result["record"]["tests"]["test1"]["instrument"]["firmware_version"] == expected
    assert "subsystems" not in result["test"]


def test_collect_robot_versions_includes_required_subsystems(monkeypatch) -> None:
    class FakeClient:
        def get_health(self):
            return {
                "name": "RightFlex",
                "robot_model": "OT-3 Standard",
                "robot_serial": "FLXA1001",
                "api_version": "9.1.1",
                "system_version": "v9.1.1",
            }

        def request(self, method, path):
            assert (method, path) == ("GET", "/subsystems/status")
            return {
                "data": [
                    {
                        "name": name,
                        "current_fw_version": "69",
                        "next_fw_version": "69",
                        "revision": "C2.0",
                        "ok": True,
                        "fw_update_needed": False,
                    }
                    for name in ("gantry_x", "gripper", "gantry_y", "head", "rear_panel")
                ]
            }

    monkeypatch.setattr(version_records, "_http_client", lambda ip, port: FakeClient())
    monkeypatch.setattr(version_records, "_read_test_version", lambda ip: "N/A")

    result = version_records._collect_robot_versions("192.168.0.123", 31950)

    assert result["barcode"] == "FLXA1001"
    assert result["test_version"] == "N/A"
    assert [item["name"] for item in result["subsystems"]] == [
        "gantry_x",
        "gantry_y",
        "head",
        "rear_panel",
    ]


def test_current_robot_versions_allows_missing_barcode(monkeypatch) -> None:
    class FakeClient:
        def get_health(self):
            return {"name": "RightFlex", "robot_model": "OT-3 Standard"}

        def request(self, method, path):
            assert (method, path) == ("GET", "/subsystems/status")
            return {
                "data": [
                    {"name": name, "current_fw_version": "69", "revision": "C2.0"}
                    for name in version_records.ROBOT_SUBSYSTEMS
                ]
            }

    monkeypatch.setattr(setting, "use_sqlite_persistence", lambda: False)
    monkeypatch.setattr(version_records, "_http_client", lambda ip, port: FakeClient())
    monkeypatch.setattr(version_records, "_read_test_version", lambda ip: "N/A")
    monkeypatch.setattr(version_records, "_read_robot_serial_ssh", lambda ip: "")

    result = version_records.get_current_robot_versions("192.168.0.123", 31950)

    assert result["barcode"] == "N/A"
    assert [item["firmware_version"] for item in result["subsystems"]] == ["69"] * 4


def test_collect_robot_versions_uses_update_server_barcode(monkeypatch) -> None:
    class FakeClient:
        def get_health(self):
            return {"name": "GRAV1", "robot_model": "OT-3 Standard"}

        def get_update_server_health(self):
            return {"serialNumber": "FLXA1020230817003"}

        def request(self, method, path):
            assert (method, path) == ("GET", "/subsystems/status")
            return {"data": []}

    monkeypatch.setattr(version_records, "_http_client", lambda ip, port: FakeClient())
    monkeypatch.setattr(version_records, "_read_test_version", lambda ip: "N/A")
    monkeypatch.setattr(version_records, "_read_robot_serial_ssh", lambda ip: "")

    result = version_records._collect_robot_versions("192.168.0.123", 31950)

    assert result["barcode"] == "FLXA1020230817003"


@pytest.mark.parametrize("use_ssh", [False, True])
def test_z_stage_requires_manual_robot_barcode_even_when_device_has_one(monkeypatch, use_ssh):
    collection = mongomock.MongoClient().db.versions
    monkeypatch.setattr(version_records, "_get_collection", lambda: collection)
    monkeypatch.setattr(version_records, "_PENDING_CAPTURES", {})

    def collect(*args, **kwargs):
        assert kwargs["use_ssh"] is use_ssh
        return {"barcode": "FLXA1001", "robot": {"api_version": "8.8.0"}, "test_version": "N/A"}

    monkeypatch.setattr(version_records, "_collect_versions", collect)
    app = FastAPI()
    app.include_router(robots.router)
    client = TestClient(app)
    response = client.post("/robots/version-records", json={
        "ip": "192.168.6.1", "product_type": "robot", "test_name": "1. Z STAGE SUBASSEMBLY TEST",
        "queried_by": "Alice", "use_ssh": use_ssh, "duro_product_id": "product", "duro_parent_id": "parent",
    })
    pending = response.json()
    assert pending["requires_barcode"] and pending["barcode_reason"] == "z_stage"
    assert collection.count_documents({}) == 0
    result = client.post("/robots/version-records/barcode", json={
        "capture_id": pending["capture_id"], "barcode": " FLXA2002 ",
    }).json()
    assert result["record"]["barcode"] == result["test"]["sn"] == "FLXA2002"
    assert result["test"]["barcode_source"] == "manual"
    assert result["test"]["robot"]["api_version"] == "8.8.0"
    assert result["test"]["duro_parent_id"] == "parent"
    assert collection.count_documents({"barcode": "FLXA1001"}) == 0


@pytest.mark.parametrize("barcode", ["N/A", "", None, "unknown", "—"])
def test_capture_requests_manual_barcode_before_saving(tmp_path: Path, monkeypatch, barcode) -> None:
    collection = SqliteDocumentStore(tmp_path / "versions-na.sqlite3")["versions"]
    monkeypatch.setattr(version_records, "_resolve_test_commit_id", lambda ref: f"sha-{ref}")
    monkeypatch.setattr(version_records, "_get_collection", lambda: collection)
    monkeypatch.setattr(
        version_records,
        "_collect_versions",
        lambda *args, **kwargs: {
            "barcode": barcode,
            "test_version": "hardware-test-1.2.3",
            "robot": {"system_version": "v9.1.1"},
            "subsystems": [],
        },
    )
    product = version_records.list_products()["products"][0]

    result = version_records.capture_version(
        ip="192.168.0.123",
        port=31950,
        product_type="robot",
        test_name=product["test_names"][1],
    )

    assert result["requires_barcode"]
    assert result["barcode_reason"] == "missing"
    assert not list(collection.find({}))
    monkeypatch.setattr(version_records, "_collect_versions", lambda *args, **kwargs: pytest.fail("read twice"))
    app = FastAPI()
    app.include_router(robots.router)
    client = TestClient(app)
    route = "/robots/version-records/barcode"
    payload = {"capture_id": result["capture_id"], "barcode": " FLXA1234 "}
    for invalid in (" ", "N/A", "unknown", "—", "bad\nbarcode"):
        assert client.post(route, json={**payload, "barcode": invalid}).status_code == 400
    assert not list(collection.find({}))
    response = client.post(route, json=payload)
    assert response.status_code == 200
    saved = response.json()
    assert saved["test"]["sn"] == "FLXA1234"
    assert saved["test"]["test_version"] == "hardware-test-1.2.3"
    assert saved["test"]["barcode_source"] == "manual"
    assert saved["record"]["barcode"] == "FLXA1234"
    assert client.post(route, json=payload).status_code == 410
    assert len(list(collection.find({}))) == 1


def test_missing_instrument_barcode_can_retry_conflict_and_expires(tmp_path, monkeypatch):
    collection = SqliteDocumentStore(tmp_path / "instruments.sqlite3")["versions"]
    collection.insert_one({"barcode": "FLXA1", "product_type": "robot"})
    monkeypatch.setattr(version_records, "_get_collection", lambda: collection)
    monkeypatch.setattr(version_records, "_collect_versions", lambda *args, **kwargs: {
        "test_version": "N/A", "instrument": {"firmware_version": "72"},
    })
    monkeypatch.setattr(version_records, "_PENDING_CAPTURES", {})
    monkeypatch.setattr(version_records, "monotonic", lambda: 0)
    params = dict(ip="192.168.6.1", port=31950, product_type="gripper", test_name="2. QC PROTOCOL",
                  queried_by="Bob", duro_product_id="product", duro_parent_id="parent")
    pending = version_records.capture_version(**params)
    with pytest.raises(ValueError):
        version_records.complete_barcode_capture(pending["capture_id"], "FLXA1")
    result = version_records.complete_barcode_capture(pending["capture_id"], "GRPV1")
    assert result["test"]["instrument"]["firmware_version"] == "72"
    assert result["test"]["duro_parent_id"] == "parent"
    assert result["record"]["queried_by"] == "Bob"
    pending = version_records.capture_version(**params)
    monkeypatch.setattr(version_records, "monotonic", lambda: 601)
    with pytest.raises(LookupError):
        version_records.complete_barcode_capture(pending["capture_id"], "GRPV2")
    assert not collection.find_one({"barcode": "GRPV2"})


def test_capture_merges_tests_for_the_same_barcode(tmp_path: Path, monkeypatch) -> None:
    collection = SqliteDocumentStore(tmp_path / "versions.sqlite3")["versions"]
    monkeypatch.setattr(version_records, "_resolve_test_commit_id", lambda ref: f"sha-{ref}")
    captured = {
        "barcode": "FLXA1001",
        "test_version": "SERIAL\nmp.robot.diagnostics-24.08.05-1",
        "robot": {"name": "RightFlex"},
        "subsystems": [],
    }
    monkeypatch.setattr(version_records, "_get_collection", lambda: collection)
    monkeypatch.setattr(version_records, "_collect_versions", lambda *args, **kwargs: captured)

    product = version_records.list_products()["products"][0]
    pending = version_records.capture_version(
        ip="192.168.0.123",
        port=31950,
        product_type="robot",
        test_name=product["test_names"][0],
        queried_by=" Alice ",
    )
    version_records.complete_barcode_capture(pending["capture_id"], "FLXA1001")
    version_records.capture_version(
        ip="192.168.0.123",
        port=31950,
        product_type="robot",
        test_name=product["test_names"][1],
        queried_by="Bob",
    )

    documents = list(collection.find({}))
    assert len(documents) == 1
    assert documents[0]["barcode"] == "FLXA1001"
    assert set(documents[0]["tests"]) == {"test1", "test2"}
    assert documents[0]["tests"]["test1"]["sn"] == "FLXA1001"
    assert documents[0]["tests"]["test1"]["test_version"] == "mp.robot.diagnostics-24.08.05-1"
    assert documents[0]["tests"]["test1"]["test_commit_hash"] == "mp.robot.diagnostics-24.08.05-1"
    assert documents[0]["tests"]["test1"]["test_commit_id"] == "sha-mp.robot.diagnostics-24.08.05-1"
    assert documents[0]["tests"]["test2"]["test_name"] == product["test_names"][1]
    assert documents[0]["tests"]["test1"]["queried_by"] == "Alice"
    assert documents[0]["tests"]["test2"]["queried_by"] == "Bob"
    assert documents[0]["queried_by"] == "Bob"


def test_business_capture_uses_mongodb(tmp_path: Path, monkeypatch) -> None:
    collection = SqliteDocumentStore(tmp_path / "mongo-double.sqlite3")["versions"]
    monkeypatch.setattr(version_records, "_resolve_test_commit_id", lambda ref: f"sha-{ref}")
    captured = {
        "barcode": "FLXA1001",
        "test_version": "hardware-test-1.2.3",
        "robot": {"name": "RightFlex"},
        "subsystems": [],
    }
    monkeypatch.setattr(setting, "use_sqlite_persistence", lambda: False)
    monkeypatch.setattr(version_records, "_get_collection", lambda: collection)
    monkeypatch.setattr(version_records, "_collect_versions", lambda *args, **kwargs: captured)

    product = version_records.list_products()["products"][0]
    result = version_records.capture_version(
        ip="192.168.0.123",
        port=31950,
        product_type="robot",
        test_name=product["test_names"][1],
    )
    history = version_records.list_history()

    assert result["storage"] == "mongodb"
    assert history["storage"] == "mongodb"
    assert history["total"] == 1
    assert history["records"][0]["barcode"] == "FLXA1001"


def test_comparison_count_survives_retests_and_duplicate_requests(monkeypatch):
    collection = mongomock.MongoClient().db.versions
    monkeypatch.setattr(version_records, "_get_collection", lambda: collection)
    app = FastAPI()
    app.include_router(robots.router)
    client = TestClient(app)
    entry = {"sn": "FLXA1001", "test_name": "1. Test", "robot_ip": "192.168.6.1", "queried_by": "Alice"}
    first = version_records._save_capture("robot", {**entry, "queried_at": "first"})
    url = f"/robots/version-history/{first['record']['_id']}/comparison"
    payload = {"test_key": first["test_key"], "queried_at": "first", "status": "FAIL"}
    assert client.post(url, json=payload).json() == {"alert_count": 1}
    assert client.post(url, json=payload).json() == {"alert_count": 1}
    second = version_records._save_capture("robot", {**entry, "queried_at": "second"})
    assert second["previous_test"] is None
    assert client.post(url, json=payload).status_code == 409
    assert client.post(url, json={**payload, "queried_at": "second", "status": "PASS"}).json() == {"alert_count": 1}
    record = version_records.list_history()["records"][0]
    assert record["tests"]["test1"]["comparison_status"] == "PASS"
    assert record["alert_count"] == 1
    assert client.post(url, json={**payload, "test_key": "test1.other"}).status_code == 400


def test_delete_history_by_id_returned_from_mongo_list(monkeypatch):
    collection = mongomock.MongoClient().test.versions
    monkeypatch.setattr(version_records, "_get_collection", lambda: collection)
    target = collection.insert_one({"barcode": "FLXA1", "tests": {}}).inserted_id
    collection.insert_one({"barcode": "FLXA2", "tests": {}})
    app = FastAPI()
    app.include_router(robots.router)
    client = TestClient(app)
    history = client.get("/robots/version-history").json()["records"]
    record_id = next(row["_id"] for row in history if row["barcode"] == "FLXA1")
    assert record_id == str(target)
    url = f"/robots/version-history/{record_id}"
    assert client.delete(url).status_code == 200
    assert client.delete(url).status_code == 404
    assert [row["barcode"] for row in collection.find({})] == ["FLXA2"]


def test_delete_history_record_removes_version_document(tmp_path: Path, monkeypatch) -> None:
    collection = SqliteDocumentStore(tmp_path / "versions-delete.sqlite3")["versions"]
    monkeypatch.setattr(version_records, "_get_collection", lambda: collection)
    collection.insert_one(
        {
            "_id": "version-record-1",
            "barcode": "FLXA1001",
            "product_type": "robot",
            "tests": {},
            "updated_at": "2026-09-21T00:00:00+00:00",
        }
    )

    deleted = version_records.delete_history_record("version-record-1")
    missing = version_records.delete_history_record("version-record-1")

    assert deleted == {"success": True, "id": "version-record-1"}
    assert missing == {"success": False, "id": "version-record-1"}
    assert version_records.list_history()["total"] == 0


def test_simulating_capture_still_uses_mongodb_storage(tmp_path: Path, monkeypatch) -> None:
    collection = SqliteDocumentStore(tmp_path / "mongo-double.sqlite3")["versions"]
    db_root = tmp_path / "db"
    monkeypatch.setattr(version_records, "_resolve_test_commit_id", lambda ref: f"sha-{ref}")
    monkeypatch.setattr(setting, "DB_ROOT", db_root)
    monkeypatch.setattr(setting, "DB_BUSINESS_DIR", db_root / "business")
    monkeypatch.setattr(setting, "DB_SIMULATING_DIR", db_root / "simulating")
    monkeypatch.setattr(version_records, "_get_collection", lambda: collection)
    monkeypatch.setattr(
        version_records,
        "_collect_versions",
        lambda *args, **kwargs: {
            "barcode": "FLXA1020250101001",
            "test_version": "SIM-TEST-1.0",
            "robot": {"name": "SimFlex"},
            "subsystems": [],
        },
    )
    runtime_mode._SIMULATING = None
    runtime_mode.set_simulating(True)

    try:
        product = version_records.list_products()["products"][0]
        result = version_records.capture_version(
            ip="192.168.6.11",
            port=31950,
            product_type="robot",
            test_name=product["test_names"][1],
        )
        history = version_records.list_history()

        assert result["storage"] == "mongodb"
        assert result["test"]["test_version"] == "SIM-TEST-1.0"
        assert history["storage"] == "mongodb"
        assert history["total"] == 1
        assert history["records"][0]["tests"]["test2"]["sn"] == "FLXA1020250101001"
        assert not (db_root / "simulating" / "platform.sqlite3").exists()
    finally:
        runtime_mode.set_simulating(False)


def test_device_commit_survives_failed_lookup_and_history_reload(monkeypatch):
    monkeypatch.setattr(version_records, "_resolve_test_commit_id", lambda ref: None)
    version = "labware_library@3.7.0_4_gcdbb0a59dc-cdbb0a59dc"
    fields = version_records._test_commit_fields(version)
    assert fields["test_version"] == version
    assert fields["test_commit_hash"] == fields["test_commit_id"] == "cdbb0a59dc"
    assert version_records._test_commit_fields("build_4_gcdbb0a59dc-dirty")["test_commit_id"] == "cdbb0a59dc"
    assert version_records._test_commit_fields("build_4_gnotasha-dirty")["test_commit_id"] == ""
    assert version_records._serialize_test_entry({"test_version": version}) == fields
    full_id = "cdbb0a59dc" + "a" * 30
    stored = {**fields, "test_commit_id": full_id}
    assert version_records._serialize_test_entry(stored) == stored


def test_test_version_normalization_and_legacy_history_enrichment(tmp_path: Path, monkeypatch) -> None:
    collection = SqliteDocumentStore(tmp_path / "versions-legacy.sqlite3")["versions"]
    monkeypatch.setattr(version_records, "_get_collection", lambda: collection)
    monkeypatch.setattr(
        version_records,
        "_resolve_test_commit_id",
        lambda ref: "4225b5a50ae98e4e0358454802b0b8b15716d803"
        if ref == "mp.gripper.diagnostics-24.08.05-1"
        else None,
    )
    collection.insert_one(
        {
            "_id": "legacy",
            "barcode": "GRPV1",
            "product_type": "gripper",
            "tests": {
                "test1": {
                    "test_name": "1. DIAGNOSTICS SOFTWARE FIRMWARE",
                    "sn": "GRPV1",
                    "robot_ip": "192.168.0.5",
                    "test_version": "SERIAL\nmp.gripper.diagnostics-24.08.05-1",
                    "queried_at": "2026-09-21T00:00:00+00:00",
                }
            },
            "updated_at": "2026-09-21T00:00:00+00:00",
        }
    )

    history = version_records.list_history()
    test = history["records"][0]["tests"]["test1"]

    assert version_records._normalize_test_version("SERIAL\nmp.gripper.diagnostics-24.08.05-1") == "mp.gripper.diagnostics-24.08.05-1"
    assert test["test_version"] == "mp.gripper.diagnostics-24.08.05-1"
    assert test["test_commit_hash"] == "mp.gripper.diagnostics-24.08.05-1"
    assert test["test_commit_id"] == "4225b5a50ae98e4e0358454802b0b8b15716d803"


def test_capture_requires_the_configured_duro_component(monkeypatch):
    database = mongomock.MongoClient().db
    monkeypatch.setattr(version_records, "_get_rule_collection", lambda: database.rules)
    monkeypatch.setattr(version_records, "_get_collection", lambda: database.versions)
    monkeypatch.setattr(version_records, "_PENDING_CAPTURES", {})
    children = [
        DuroVersionComponent(id="first", name="NEW FIXTURE"),
        DuroVersionComponent(id="second", name="NEW FIXTURE"),
        DuroVersionComponent(id="stage", name="FLEX ROBOT - Z STAGE SUBASSEMBLY TEST TOUCHPOINT"),
        DuroVersionComponent(id="excluded", name="DISABLED", comparison_enabled=False),
    ]
    group = DuroVersionGroup(product_id="robot-id", parent_id="versions", children=children)
    catalog = DuroVersionCatalogResponse(groups=[group])
    monkeypatch.setattr(version_records.duro_service, "get_version_catalog", lambda: catalog)
    monkeypatch.setattr(version_records, "apply_catalog_settings", lambda data: data)
    calls = []

    def collect(*args, **kwargs):
        calls.append(args)
        return {"barcode": "FLXA1001", "test_version": "N/A"}

    monkeypatch.setattr(version_records, "_collect_versions", collect)
    app = FastAPI()
    app.include_router(robots.router)
    client = TestClient(app)
    scope = {"product_type": "robot", "duro_product_id": "robot-id", "duro_parent_id": "versions"}
    rule = {
        **scope, "product_name": "Robot", "duro_product_label": "OT3", "duro_parent_label": "Firmware",
        "test_names": ["NEW FIXTURE"], "duro_component_ids": ["first"], "fields": ["firmware"],
    }
    rules = "/robots/version-comparison-rules"
    capture = "/robots/version-records"
    payload = {**scope, "ip": "192.168.6.1", "queried_by": "Alice", "test_name": "NEW FIXTURE"}
    for invalid in ("excluded", "unknown"):
        assert client.post(rules, json={**rule, "duro_component_ids": [invalid]}).status_code == 400
    created = client.post(rules, json=rule).json()
    assert created["duro_component_ids"] == ["first"]
    assert client.post(capture, json={**payload, "duro_component_id": "second"}).status_code == 400
    assert client.post(capture, json={**payload, "duro_component_id": "first", "duro_product_id": "oem"}).status_code == 400
    assert not calls
    url = f"{rules}/{created['_id']}"
    updated = client.put(url, json={**rule, "duro_component_ids": ["first", "second", "stage"]}).json()
    assert updated["test_names"] == [child.name for child in children[:3]]
    for component_id in ("first", "second"):
        result = client.post(capture, json={**payload, "duro_component_id": component_id}).json()
        assert result["record"]["tests"][result["test_key"]]["duro_component_id"] == component_id
    assert len(result["record"]["tests"]) == 2
    pending = client.post(capture, json={**payload, "duro_component_id": "stage"}).json()
    assert pending["barcode_reason"] == "z_stage"
    group.children[0].comparison_enabled = False
    assert client.post(capture, json={**payload, "duro_component_id": "first"}).status_code == 400
    assert client.delete(url).status_code == 200
    assert client.post(capture, json={**payload, "duro_component_id": "second"}).status_code == 400
    assert len(calls) == 3


def test_manual_fields_are_scoped_to_saved_rules_and_reordering_keeps_history(monkeypatch):
    database = mongomock.MongoClient().db
    monkeypatch.setattr(version_records, "_get_rule_collection", lambda: database.rules)
    monkeypatch.setattr(version_records, "_get_collection", lambda: database.versions)
    monkeypatch.setattr(version_records, "_duro_tests", lambda *args: {"fixture": "Fixture"})
    monkeypatch.setattr(version_records, "_collect_versions", lambda *args, **kwargs: {
        "barcode": "FLXA1001", "test_version": "N/A",
    })
    scope = dict(product_type="robot", duro_product_id="ot3", duro_parent_id="versions")
    rule = dict(**scope, fields=["firmware"], test_names=["复测", "Fixture"],
                duro_component_ids=["manual:复测", "fixture"])
    for invalid in ("manual:", "manual: ", "manual:bad\nname", "manual:" + "x" * 201):
        with pytest.raises(ValueError):
            version_records.create_comparison_rule({**rule, "duro_component_ids": [invalid]})
    created = version_records.create_comparison_rule(rule)
    assert created["test_names"] == ["复测", "Fixture"]
    params = dict(**scope, ip="192.168.6.1", port=31950, test_name="复测", duro_component_id="manual:复测")
    with pytest.raises(ValueError):
        version_records.capture_version(**{**params, "duro_component_id": "manual:未配置"})
    first = version_records.capture_version(**params)
    assert first["test"]["test_name"] == "复测"
    updated = version_records.update_comparison_rule(
        created["_id"], {**rule, "duro_component_ids": ["fixture", "manual:复测"]},
    )
    assert updated["test_names"] == ["Fixture", "复测"]
    second = version_records.capture_version(**params)
    assert first["test_key"] == second["test_key"]
    assert len(second["record"]["tests"]) == 1


def test_comparison_rule_crud_uses_mongodb_collection(tmp_path: Path, monkeypatch) -> None:
    collection = SqliteDocumentStore(tmp_path / "rules.sqlite3")["rules"]
    monkeypatch.setattr(version_records, "_get_rule_collection", lambda: collection)

    payload = {
        "product_type": "robot",
        "product_name": "Robot",
        "duro_product_id": "duro-product",
        "duro_product_label": "Duro Product",
        "duro_parent_id": "parent",
        "duro_parent_label": "Software / Firmware",
        "test_names": ["1. Z STAGE SUBASSEMBLY TEST"],
        "fields": ["test_version", "app_version", "firmware"],
    }

    created = version_records.create_comparison_rule(payload)
    assert created["product_type"] == "robot"
    assert created["fields"] == ["test_version", "app_version", "firmware"]

    listed = version_records.list_comparison_rules()
    assert listed["storage"] == "mongodb"
    assert listed["total"] == 1

    updated = version_records.update_comparison_rule(
        created["_id"],
        {**payload, "fields": ["test_version"]},
    )
    assert updated["fields"] == ["test_version"]

    deleted = version_records.delete_comparison_rule(created["_id"])
    assert deleted["success"] is True
    assert version_records.list_comparison_rules()["total"] == 0
