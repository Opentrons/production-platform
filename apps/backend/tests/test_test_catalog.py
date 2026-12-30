import mongomock
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from api.routers import test_management as routes
from modules.test_management.domain.repositories import TestCaseRepository as Repository
from modules.test_management.domain.services.test_case_service import TestCaseService as Service


@pytest.fixture
def client(monkeypatch):
    db = mongomock.MongoClient().test_catalog
    repo = Repository()
    monkeypatch.setattr(repo, "_database", lambda: db)
    monkeypatch.setattr(routes, "test_case_service", Service(repo))
    app = FastAPI()
    app.include_router(routes.router)
    with TestClient(app) as api:
        yield api


def make_case(client, product="flex", group="QC"):
    result = client.post("/test-cases", json={
        "product_id": product, "product_name": product, "test_type": group,
        "name": "Test", "command": "test",
    })
    assert result.status_code == 200
    return result.json()


def test_rename_product_and_type_preserves_other_branches(client):
    a = make_case(client)
    b = make_case(client, group="压力")
    c = make_case(client, product="vm")
    assert client.put("/test-products", json={"product_id": "flex", "product_name": " FLEX "}).status_code == 204
    url = "/test-products/flex/types"
    assert client.put(url, params={"test_type": "QC"}, json={"test_type": "压力"}).status_code == 409
    assert client.put(url, params={"test_type": "QC"}, json={"test_type": "装配 / QC"}).status_code == 204
    stored = client.get("/test-cases/" + a["id"]).json()
    assert stored["test_type"] == "装配 / QC"
    assert stored["product_name"] == "FLEX"
    assert stored["revision"] == 3
    assert stored["nodes"] == a["nodes"]
    assert client.get("/test-cases/" + b["id"]).json()["test_type"] == "压力"
    assert client.get("/test-cases/" + c["id"]).json()["product_name"] == "vm"
    assert {g["test_type"] for g in client.get("/test-cases/tree").json()["products"][0]["groups"]} == {"装配 / QC", "压力"}


def test_delete_only_empty_branches_and_keep_archived_case(client):
    item = make_case(client, group="A / B")
    case_url = "/test-cases/" + item["id"]
    url = "/test-products/flex/types"
    params = {"test_type": "A / B"}
    assert client.delete(url, params=params).status_code == 409
    assert client.delete(case_url).status_code == 200
    assert client.delete("/test-products?product_id=flex").status_code == 409
    assert client.delete(url, params=params).status_code == 204
    assert client.delete("/test-products?product_id=flex").status_code == 204
    assert client.get("/test-cases/tree").json()["products"] == []
    assert client.get(case_url).json()["status"] == "archived"


def test_invalid_edits_do_not_overwrite_catalog(client):
    make_case(client)
    product = {"product_id": "flex", "product_name": " "}
    assert client.put("/test-products", json=product).status_code == 400
    assert client.put("/test-products/flex/types?test_type=QC", json={"test_type": " "}).status_code == 400
    product["product_name"] = "Existing"
    assert client.post("/test-products", json=product).status_code == 400
    assert client.put("/test-products", json=product).status_code == 204
    assert make_case(client)["product_name"] == "Existing"
