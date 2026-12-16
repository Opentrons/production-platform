from copy import deepcopy

from fastapi import FastAPI
from fastapi.testclient import TestClient
import mongomock
import pytest
from pydantic import ValidationError
from pymongo.errors import ServerSelectionTimeoutError

from api.models import RobotVersionCaptureRequest
from api.routers import test_versions
from modules.duro import version_settings
from modules.duro.models import (
    DuroVersionCatalogResponse,
    DuroVersionComponent,
    DuroVersionGroup,
    DuroVersionSettingsUpdate,
)


@pytest.fixture
def collection(monkeypatch):
    collection = mongomock.MongoClient().test.settings
    monkeypatch.setattr(version_settings, "_get_collection", lambda: collection)
    return collection


@pytest.fixture
def catalog():
    return DuroVersionCatalogResponse(groups=[
        DuroVersionGroup(
            product_id=product,
            parent_id="parent",
            children=[DuroVersionComponent(
                id="child", app_version="9.1.0", firmware_version="69",
                test_commit_id="a" * 40,
            )],
        )
        for product in ("product-1", "product-2")
    ])


def update(catalog, **values):
    return version_settings.update_component_settings(catalog, DuroVersionSettingsUpdate(
        product_id="product-1", parent_id="parent", component_id="child", **values,
    ))


def test_defaults_and_settings_do_not_mutate_cached_catalog(collection, catalog):
    original = deepcopy(catalog.model_dump())
    result = version_settings.apply_catalog_settings(catalog)
    assert all(child.comparison_enabled for group in result.groups for child in group.children)
    assert not result.groups[0].children[0].updated
    child = update(catalog, comparison_enabled=False, app_version="9.2.0", test_commit_id="b" * 40)
    assert not child.comparison_enabled
    assert child.updated
    assert child.original_versions["app_version"] == "9.1.0"
    assert child.test_commit_id == "b" * 40
    assert catalog.model_dump() == original


def test_settings_persist_and_are_scoped_to_product_parent_component(collection, catalog):
    update(catalog, comparison_enabled=False)
    update(catalog, firmware_version="72")
    result = version_settings.apply_catalog_settings(catalog)
    child = result.groups[0].children[0]
    assert child.firmware_version == "72"
    assert not child.comparison_enabled
    assert result.groups[1].children[0].firmware_version == "69"
    assert result.groups[1].children[0].comparison_enabled
    assert collection.count_documents({}) == 1
    update(catalog, comparison_enabled=True)
    assert version_settings.apply_catalog_settings(catalog).groups[0].children[0].firmware_version == "72"


def test_refresh_uses_current_duro_original_and_reset_retains_selection(collection, catalog):
    update(catalog, comparison_enabled=False, app_version="9.2.0")
    catalog.groups[0].children[0].app_version = "9.2.0"
    child = version_settings.apply_catalog_settings(catalog).groups[0].children[0]
    assert not child.updated
    catalog.groups[0].children[0].app_version = "9.3.0"
    child = version_settings.apply_catalog_settings(catalog).groups[0].children[0]
    assert child.updated
    assert child.original_versions["app_version"] == "9.3.0"
    restored = update(catalog, reset_versions=True)
    assert restored.app_version == "9.3.0"
    assert not restored.updated
    assert not restored.comparison_enabled


def test_clear_one_version_does_not_overwrite_other_fields(collection, catalog):
    update(catalog, app_version="9.2.0", firmware_version="72")
    child = update(catalog, test_commit_id=None)
    assert child.app_version == "9.2.0"
    assert child.firmware_version == "72"
    assert child.test_commit_id is None
    assert child.updated


def test_unknown_component_is_not_persisted(collection, catalog):
    with pytest.raises(ValueError):
        version_settings.update_component_settings(catalog, DuroVersionSettingsUpdate(
            product_id="missing", parent_id="parent", component_id="child", comparison_enabled=False,
        ))
    assert collection.count_documents({}) == 0


def test_version_settings_routes_and_commit_validation(collection, catalog, monkeypatch):
    monkeypatch.setattr(test_versions.duro_service, "get_version_catalog", lambda **kwargs: catalog)
    app = FastAPI()
    app.include_router(test_versions.router)
    client = TestClient(app)
    payload = dict(product_id="product-1", parent_id="parent", component_id="child")
    assert client.patch("/test-versions/duro/component-settings", json={**payload, "test_commit_id": "not-a-hash"}).status_code == 422
    response = client.patch("/test-versions/duro/component-settings", json={**payload, "firmware_version": "72"})
    assert response.status_code == 200
    assert response.json()["updated"]
    response = client.get("/test-versions/duro")
    assert response.status_code == 200
    assert response.json()["groups"][0]["children"][0]["firmware_version"] == "72"


def test_capture_request_requires_nonblank_signature():
    payload = dict(ip="192.168.0.123", product_type="robot", test_name="1. Test")
    for signature in (None, "", "   ", "A" * 121):
        with pytest.raises(ValidationError):
            RobotVersionCaptureRequest(**payload, queried_by=signature)
    assert RobotVersionCaptureRequest(**payload, queried_by="Alice").queried_by == "Alice"


def test_mongodb_failure_returns_503_without_local_fallback(catalog, monkeypatch):
    def unavailable():
        raise ServerSelectionTimeoutError("MongoDB unavailable")

    monkeypatch.setattr(version_settings, "_get_collection", unavailable)
    monkeypatch.setattr(test_versions.duro_service, "get_version_catalog", lambda **kwargs: catalog)
    app = FastAPI()
    app.include_router(test_versions.router)
    client = TestClient(app)
    assert client.get("/test-versions/duro").status_code == 503
    response = client.patch("/test-versions/duro/component-settings", json={
        "product_id": "product-1", "parent_id": "parent", "component_id": "child", "comparison_enabled": False,
    })
    assert response.status_code == 503
