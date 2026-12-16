from __future__ import annotations

from datetime import datetime, timezone
from hashlib import sha256
import json

import core.config as setting
from core.database import mongodb
from modules.duro.models import (
    DuroVersionCatalogResponse,
    DuroVersionComponent,
    DuroVersionSettingsUpdate,
)


VERSION_FIELDS = ("app_version", "firmware_version", "test_commit_id")


def _get_collection():
    if mongodb.client is None and not mongodb.connect():
        raise RuntimeError("MongoDB 连接失败，无法读取或保存 Duro 版本设置")
    return mongodb.get_database(setting.MESSAGE_COLLECTION)["DuroVersionSettings"]


def _key(product_id: str, parent_id: str, component_id: str) -> str:
    return sha256(json.dumps([product_id, parent_id, component_id]).encode()).hexdigest()


def _apply(child: DuroVersionComponent, document: dict) -> DuroVersionComponent:
    result = child.model_copy(deep=True)
    result.comparison_enabled = document.get("comparison_enabled", True)
    result.original_versions = {field: getattr(child, field) for field in VERSION_FIELDS}
    for field, value in document.get("overrides", {}).items():
        if field in VERSION_FIELDS:
            setattr(result, field, value)
    result.updated = any(
        (getattr(result, field) or "") != (getattr(child, field) or "")
        for field in VERSION_FIELDS
    )
    return result


def apply_catalog_settings(catalog: DuroVersionCatalogResponse) -> DuroVersionCatalogResponse:
    documents = {item["_id"]: item for item in _get_collection().find({})}
    result = catalog.model_copy(deep=True)
    for group in result.groups:
        group.children = [
            _apply(child, documents.get(_key(group.product_id, group.parent_id, child.id), {}))
            for child in group.children
        ]
    return result


def update_component_settings(
    catalog: DuroVersionCatalogResponse, payload: DuroVersionSettingsUpdate
) -> DuroVersionComponent:
    child = next(
        (
            child
            for group in catalog.groups
            if group.product_id == payload.product_id and group.parent_id == payload.parent_id
            for child in group.children
            if child.id == payload.component_id
        ),
        None,
    )
    if child is None:
        raise ValueError("Duro 子组件不存在，请刷新后重试")
    updates = payload.model_dump(exclude_unset=True)
    changed = {
        "product_id": payload.product_id,
        "parent_id": payload.parent_id,
        "component_id": payload.component_id,
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }
    if payload.comparison_enabled is not None:
        changed["comparison_enabled"] = payload.comparison_enabled
    if not payload.reset_versions:
        for field in VERSION_FIELDS:
            if field in updates:
                changed[f"overrides.{field}"] = updates[field] or None
    mutation = {"$set": changed}
    if payload.reset_versions:
        mutation["$unset"] = {"overrides": ""}
    collection = _get_collection()
    key = _key(payload.product_id, payload.parent_id, payload.component_id)
    collection.update_one({"_id": key}, mutation, upsert=True)
    return _apply(child, collection.find_one({"_id": key}) or {})
