from __future__ import annotations

from datetime import datetime

import pytest
from bson import ObjectId
from fastapi import FastAPI
from fastapi.testclient import TestClient

from api.router import router as api_router
from api.routers import integrations
from core import config
from modules.data_analysis import data as data_service


ACCESS_TOKEN = "integration-test-token-" * 2
AUTHORIZATION = {"Authorization": f"Bearer {ACCESS_TOKEN}"}


class FakeAggregateCollection:
    def __init__(self, responses: list[list[dict]]) -> None:
        self.responses = responses
        self.pipelines: list[list[dict]] = []

    def aggregate(self, pipeline: list[dict]):
        self.pipelines.append(pipeline)
        return iter(self.responses.pop(0))


class FakeDatabase:
    def __init__(self, collection: FakeAggregateCollection) -> None:
        self.collection = collection

    def list_collection_names(self) -> list[str]:
        return ["pipette_alpha", "pipette_beta", "unrelated"]

    def __getitem__(self, name: str) -> FakeAggregateCollection:
        assert name == "pipette_alpha"
        return self.collection


def _integration_client(monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.setattr(config, "COLLECTION_DATA_ACCESS_TOKEN", ACCESS_TOKEN)
    app = FastAPI()
    app.include_router(api_router, prefix="/api")
    return TestClient(app)


def test_integration_route_requires_its_own_bearer_token(monkeypatch: pytest.MonkeyPatch) -> None:
    expected = {
        "data": [],
        "count": 0,
        "limit": 200,
        "has_more": False,
        "next_cursor": None,
        "collection": "__all__",
        "snapshot_time": "2026-08-18T00:00:00Z",
    }
    monkeypatch.setattr(data_service, "get_collection_data_cursor", lambda **kwargs: expected)
    client = _integration_client(monkeypatch)

    assert client.get("/api/integrations/collection-data").status_code == 401
    client.cookies.set("production_access_token", "valid-platform-session")
    assert client.get("/api/integrations/collection-data").status_code == 401
    client.cookies.clear()
    assert client.get(
        "/api/integrations/collection-data",
        headers={"Authorization": "Bearer wrong-token"},
    ).status_code == 401

    response = client.get("/api/integrations/collection-data", headers=AUTHORIZATION)
    assert response.status_code == 200
    assert response.json() == expected


def test_integration_route_reports_unconfigured_token(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(config, "COLLECTION_DATA_ACCESS_TOKEN", "")
    app = FastAPI()
    app.include_router(integrations.router, prefix="/api")
    response = TestClient(app).get(
        "/api/integrations/collection-data",
        headers=AUTHORIZATION,
    )

    assert response.status_code == 503
    assert response.json()["detail"]["code"] == "integration.configuration_error"


def test_cursor_query_returns_only_public_fields_and_builds_next_page(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    first_id = ObjectId("64f000000000000000000003")
    second_id = ObjectId("64f000000000000000000002")
    third_id = ObjectId("64f000000000000000000001")
    collection = FakeAggregateCollection(
        responses=[
            [
                {
                    "_id": first_id,
                    "collection": "pipette_alpha",
                    "update_time": datetime(2026, 8, 18, 12, 0, 0),
                    "sn": "SN-003",
                    "model": "P1000M",
                    "type": "Opentrons",
                    "total_result": "PASS",
                    "failures": "N/A",
                    "csv_link": "must-not-be-exposed",
                },
                {
                    "_id": second_id,
                    "collection": "pipette_beta",
                    "update_time": datetime(2026, 8, 18, 11, 0, 0),
                    "serial_number": "SN-002",
                    "model": "P1000M",
                    "type": "Opentrons",
                    "total_qc_result": "FAIL",
                    "failures": "Leak Check",
                },
                {
                    "_id": third_id,
                    "collection": "pipette_beta",
                    "update_time": datetime(2026, 8, 18, 10, 0, 0),
                    "barcode": "SN-001",
                },
            ],
            [
                {
                    "_id": third_id,
                    "collection": "pipette_beta",
                    "update_time": datetime(2026, 8, 18, 10, 0, 0),
                    "barcode": "SN-001",
                    "model": "P50S",
                    "type": "Millipore",
                    "total_result": "PASS",
                }
            ],
        ]
    )
    monkeypatch.setattr(data_service, "get_data_database", lambda: FakeDatabase(collection))

    first_page = data_service.get_collection_data_cursor(limit=2, model="P1000M")

    assert first_page["count"] == 2
    assert first_page["has_more"] is True
    assert first_page["next_cursor"]
    assert first_page["data"][1]["sn"] == "SN-002"
    assert first_page["data"][1]["total_result"] == "FAIL"
    assert first_page["data"][1]["failure"] == "Leak Check"
    assert set(first_page["data"][0]) == {
        "record_key", "sync_updated_at", "repair_confirmation",
        "repair_confirmed_by", "repair_confirmation_updated_at",
        "collection",
        "failure",
        "update_time",
        "sn",
        "model",
        "type",
        "total_result",
    }
    assert collection.pipelines[0][-3] == {
        "$sort": {"update_time": -1, "collection": 1, "_id": -1}
    }
    assert collection.pipelines[0][-2] == {"$limit": 3}
    assert {"model": "P1000M"} in collection.pipelines[0][0]["$match"]["$and"]

    second_page = data_service.get_collection_data_cursor(
        limit=2,
        model="P1000M",
        cursor=first_page["next_cursor"],
    )

    assert second_page["count"] == 1
    assert second_page["has_more"] is False
    assert second_page["next_cursor"] is None
    assert second_page["snapshot_time"] == first_page["snapshot_time"]
    assert "$or" in collection.pipelines[1][-4]["$match"]

    with pytest.raises(data_service.InvalidCollectionCursor):
        data_service.get_collection_data_cursor(
            limit=2,
            model="P50S",
            cursor=first_page["next_cursor"],
        )


def test_invalid_cursor_returns_bad_request(monkeypatch: pytest.MonkeyPatch) -> None:
    client = _integration_client(monkeypatch)
    response = client.get(
        "/api/integrations/collection-data?cursor=not-a-valid-cursor",
        headers=AUTHORIZATION,
    )

    assert response.status_code == 400
    assert response.json()["detail"]["code"] == "integration.invalid_cursor"


def test_model_query_parameter_is_forwarded_to_the_integration_service(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: dict = {}

    def fake_get_collection_data_cursor(**kwargs):
        calls.update(kwargs)
        return {
            "data": [],
            "count": 0,
            "limit": kwargs["limit"],
            "has_more": False,
            "next_cursor": None,
            "collection": kwargs["collection_name"],
            "snapshot_time": "2026-08-18T00:00:00Z",
        }

    monkeypatch.setattr(data_service, "get_collection_data_cursor", fake_get_collection_data_cursor)
    client = _integration_client(monkeypatch)
    response = client.get(
        "/api/integrations/collection-data",
        params={"model": "P1000M", "limit": 500},
        headers=AUTHORIZATION,
    )

    assert response.status_code == 200
    assert calls["model"] == "P1000M"
    assert calls["limit"] == 500


def test_sync_time_route_validation_and_response(monkeypatch):
    calls = {}
    document = {
        "_id": ObjectId(), "collection": "pipette_alpha", "sn": "same-sn",
        "update_time": datetime(2026, 1, 1), "sync_updated_at": datetime(2026, 2, 1),
        "repair_confirmation": "Seal replaced", "repair_confirmed_by": "Reviewer",
        "repair_confirmation_updated_at": datetime(2026, 2, 1),
        "csv_link": "private",
    }
    item = data_service._public_collection_item(document)
    def query(**kwargs):
        calls.update(kwargs)
        return {"data": [item], "count": 1, "limit": 200, "has_more": False,
                "next_cursor": None, "collection": "__all__", "snapshot_time": "2026-03-01T00:00:00Z"}
    monkeypatch.setattr(data_service, "get_collection_data_cursor", query)
    client = _integration_client(monkeypatch)
    response = client.get("/api/integrations/collection-data", headers=AUTHORIZATION,
                          params={"time_field": "sync_updated_at", "updated_after": "2026-01-31"})
    assert response.status_code == 200
    assert calls["time_field"] == "sync_updated_at"
    assert calls["start_date"] == "2026-01-31"
    result = response.json()["data"][0]
    assert result["repair_confirmation"] == "Seal replaced"
    assert result["repair_confirmed_by"] == "Reviewer"
    assert result["repair_confirmation_updated_at"] == "2026-02-01T00:00:00Z"
    assert result["sync_updated_at"] == "2026-02-01T00:00:00Z"
    assert "csv_link" not in result and "_id" not in result
    assert client.get("/api/integrations/collection-data", headers=AUTHORIZATION,
                      params={"time_field": "unsupported"}).status_code == 422


def test_record_key_is_stable_and_distinguishes_runs_collections_and_databases(monkeypatch):
    document = {"_id": ObjectId(), "collection": "pipette_alpha", "sn": "same-sn",
                "update_time": datetime(2026, 1, 1)}
    key = data_service._public_collection_item(document)["record_key"]
    assert len(key) == 64
    assert data_service._public_collection_item(document | {"repair_confirmation": "Updated"})["record_key"] == key
    assert data_service._public_collection_item(document | {"_id": ObjectId()})["record_key"] != key
    assert data_service._public_collection_item(document | {"collection": "pipette_beta"})["record_key"] != key
    monkeypatch.setattr(config, "DATA_DB_NAME", "another_database")
    assert data_service._public_collection_item(document)["record_key"] != key


def test_sync_pagination_uses_sync_time_for_filters_order_ties_and_scope(monkeypatch):
    from datetime import timedelta
    snapshot = datetime.utcnow()
    changed = snapshot - timedelta(seconds=10)
    old = changed - timedelta(days=30)
    ids = [ObjectId() for _ in range(3)]
    rows = [{"_id": identity, "collection": "pipette_alpha", "update_time": old,
             "sync_updated_at": changed, "repair_confirmation": None,
             "repair_confirmed_by": None} for identity in sorted(ids, reverse=True)]
    collection = FakeAggregateCollection([rows, rows[1:]])
    monkeypatch.setattr(data_service, "get_data_database", lambda: FakeDatabase(collection))
    filters = {"time_field": "sync_updated_at", "start_date": old.isoformat(), "end_date": snapshot.isoformat()}
    first = data_service.get_collection_data_cursor(limit=1, **filters)
    second = data_service.get_collection_data_cursor(limit=2, cursor=first["next_cursor"], **filters)
    assert first["snapshot_time"] == second["snapshot_time"]
    assert len({item["record_key"] for item in first["data"] + second["data"]}) == 3
    pipeline = collection.pipelines[0]
    assert pipeline[0] == {"$addFields": {"sync_updated_at": data_service._sync_time_expression()}}
    bounds = pipeline[1]["$match"]["$and"]
    assert bounds[0]["sync_updated_at"] == {"$gte": old, "$lte": snapshot}
    assert "$lte" in bounds[1]["sync_updated_at"]
    assert pipeline[-3]["$sort"] == {"sync_updated_at": -1, "collection": 1, "_id": -1}
    union = next(stage["$unionWith"] for stage in pipeline if "$unionWith" in stage)
    assert union["pipeline"][0] == pipeline[0]
    position = collection.pipelines[1][-4]["$match"]["$or"]
    assert all("sync_updated_at" in branch and "update_time" not in branch for branch in position)
    assert first["data"][0]["repair_confirmation"] is None
    with pytest.raises(data_service.InvalidCollectionCursor):
        data_service.get_collection_data_cursor(limit=2, cursor=first["next_cursor"],
                                                **(filters | {"time_field": "update_time"}))


def test_sync_query_reads_legacy_records_and_confirmation_only_changes(monkeypatch):
    import mongomock
    database = mongomock.MongoClient().test_data
    collection = database.pipette_alpha
    old = datetime(2026, 1, 1)
    changed = datetime(2026, 2, 1)
    collection.insert_many([
        {"sn": "legacy", "update_time": old},
        {"sn": "confirmation", "update_time": old, "sync_updated_at": changed,
         "repair_confirmation_updated_at": changed, "repair_confirmation": "Fixed"},
        {"sn": "cleared", "update_time": old, "sync_updated_at": old,
         "repair_confirmation_updated_at": changed, "repair_confirmation": None},
    ])
    monkeypatch.setattr(data_service, "get_data_database", lambda: database)
    page = data_service.get_collection_data_cursor(time_field="sync_updated_at", start_date=changed.isoformat())
    assert {item["sn"] for item in page["data"]} == {"confirmation", "cleared"}
    assert all(item["sync_updated_at"] == "2026-02-01T00:00:00Z" for item in page["data"])
    legacy = data_service.get_collection_data_cursor(time_field="sync_updated_at", limit=1,
                                                    end_date=old.isoformat())["data"][0]
    assert legacy["sn"] == "legacy"
    assert legacy["sync_updated_at"] == "2026-01-01T00:00:00Z"
    assert legacy["repair_confirmation_updated_at"] is None
    assert data_service.get_collection_data_cursor(start_date=changed.isoformat())["data"] == []


@pytest.mark.parametrize("upsert", [False, True])
def test_upload_insert_and_repeat_update_advance_sync_time(upsert):
    import mongomock
    from modules.uploads.handler.upload import UploadData
    uploader = UploadData.__new__(UploadData)
    uploader.mongo = mongomock.MongoClient()
    uploader.upload_session_repo = None
    result = {"sn": "same-sn", "total_result": "FAIL"}
    if upsert:
        result["upload_record_id"] = "retry-safe-upload"
    assert uploader.fill_database_with_result("test_data", "pipette_alpha", result)[0]
    collection = uploader.mongo.test_data.pipette_alpha
    before = collection.find_one()
    assert isinstance(before["sync_updated_at"], datetime)
    if upsert:
        old = datetime(2026, 1, 1)
        collection.update_one({"_id": before["_id"]}, {"$set": {"sync_updated_at": old}})
        assert uploader.fill_database_with_result("test_data", "pipette_alpha", result | {"failure": "New result"})[0]
        assert collection.count_documents({}) == 1
        assert collection.find_one()["sync_updated_at"] > old


def test_combined_upload_advances_sync_and_dates_confirmation_clear():
    import mongomock
    from modules.uploads.handler.upload import UploadData
    uploader = UploadData.__new__(UploadData)
    uploader.mongo = mongomock.MongoClient()
    uploader.upload_session_repo = None
    collection = uploader.mongo.test_data.pipette_alpha
    assert uploader.edit_database_with_result("test_data", "pipette_alpha", {"sn": "same-sn"},
                                             {"sn": "same-sn", "failure": "Leak"})[0]
    old = datetime(2026, 1, 1)
    collection.update_one({"sn": "same-sn"}, {"$set": {"sync_updated_at": old,
                           "repair_confirmation": "Old fix", "repair_confirmed_by": "Reviewer"}})
    before = collection.find_one()
    UploadData._update_combined_record(collection, {"sn": "same-sn"}, before,
                                      {"repair_confirmation": None, "repair_confirmed_by": None})
    cleared = collection.find_one()
    assert cleared["sync_updated_at"] > old
    assert cleared["repair_confirmation_updated_at"] > old
    assert cleared["repair_confirmation"] is None
    assert cleared["update_time"] == before["update_time"]
    assert uploader.edit_database_with_result("test_data", "pipette_alpha", {"sn": "same-sn"},
                                             {"sn": "same-sn", "failure": "Retested"})[0]
    assert collection.find_one()["repair_confirmation_updated_at"] == cleared["repair_confirmation_updated_at"]


def test_sync_cursor_paginates_equal_timestamps_without_losing_records(monkeypatch):
    import mongomock
    database = mongomock.MongoClient().test_data
    old = datetime(2026, 1, 1)
    changed = datetime(2026, 2, 1)
    database.pipette_alpha.insert_many([
        {"sn": "same-sn", "update_time": old, "sync_updated_at": changed} for _ in range(5)
    ])
    monkeypatch.setattr(data_service, "get_data_database", lambda: database)
    keys = []
    cursor = None
    while True:
        page = data_service.get_collection_data_cursor(time_field="sync_updated_at", cursor=cursor,
                                                       limit=2, start_date=changed.isoformat())
        keys.extend(item["record_key"] for item in page["data"])
        cursor = page["next_cursor"]
        if cursor is None:
            break
        assert len(keys) <= 5
    assert len(keys) == len(set(keys)) == 5


def test_sync_utc_clock_takes_priority_over_legacy_local_upload_time(monkeypatch):
    import mongomock
    database = mongomock.MongoClient().test_data
    database.pipette_alpha.insert_one({
        "update_time": datetime(2026, 2, 1, 16),
        "sync_updated_at": datetime(2026, 2, 1, 8),
    })
    monkeypatch.setattr(data_service, "get_data_database", lambda: database)
    page = data_service.get_collection_data_cursor(time_field="sync_updated_at",
                                                   end_date="2026-02-01T09:00:00Z")
    assert page["data"][0]["sync_updated_at"] == "2026-02-01T08:00:00Z"
    assert page["data"][0]["update_time"] == "2026-02-01T16:00:00Z"
