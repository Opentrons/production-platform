from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any

from core.database import mongodb
from modules.test_management.domain.config import (
    TEST_CASE_CATALOG_COLLECTION_NAME,
    TEST_CASE_COLLECTION_NAME,
    TEST_CASE_DB_NAME,
)
from modules.test_management.domain.models.domain import (
    ExecutionSummary,
    TestCase,
    TestCaseCreate,
    TestCaseUpdate,
    TestExecutionRunResponse,
    TestProduct,
    TestProductCreate,
    TestType,
    TestTypeCreate,
)


def dump_model(model: Any, *, exclude_unset: bool = False) -> dict[str, Any]:
    if hasattr(model, "model_dump"):
        return model.model_dump(exclude_unset=exclude_unset)
    return model.dict(exclude_unset=exclude_unset)


def doc_datetime(value: Any) -> datetime:
    return value if isinstance(value, datetime) else datetime.now(timezone.utc)


class TestCaseRepository:
    """Repository boundary for the test_cases collection."""

    def __init__(self) -> None:
        self._indexes_ready = False
        self._history_index_ready = False

    def _history(self):
        collection = self._database()["test_execution_history"]
        if not self._history_index_ready:
            collection.create_index([("owner_id", 1), ("created_at", -1)])
            self._history_index_ready = True
        return collection

    def save_execution(self, run: TestExecutionRunResponse) -> None:
        document = run.model_dump(mode="json", exclude={"events": {"__all__": {"value"}}})
        document["owner_id"] = run.owner_id
        self._history().replace_one({"_id": run.id}, document, upsert=True)

    def _fill_execution_labels(self, rows: list[dict[str, Any]]) -> None:
        missing = {row["case_id"] for row in rows if not row.get("product_name") or not row.get("test_type")}
        if not missing:
            return
        cases = {
            case["id"]: case for case in self._collection().find(
                {"id": {"$in": list(missing)}}, {"id": 1, "product_name": 1, "test_type": 1}
            )
        }
        for row in rows:
            case = cases.get(row["case_id"], {})
            for field in ("product_name", "test_type"):
                row[field] = row.get(field) or case.get(field)

    def execution_filters(self, owner_id: str) -> set[tuple[str, str]]:
        groups = self._history().aggregate([
            {"$match": {"owner_id": owner_id}},
            {"$group": {"_id": {
                "case_id": "$case_id", "product_name": "$product_name", "test_type": "$test_type",
            }}},
        ])
        rows = [group["_id"] for group in groups]
        self._fill_execution_labels(rows)
        return {(row.get("product_name") or "", row.get("test_type") or "") for row in rows}

    def list_executions(
        self,
        owner_id: str,
        *,
        exclude_ids: list[str],
        offset: int,
        limit: int,
        status: str | None = None,
        mode: str | None = None,
        search: str | None = None,
        product_name: str | None = None,
        test_type: str | None = None,
    ) -> list[ExecutionSummary]:
        query: dict[str, Any] = {"owner_id": owner_id, "_id": {"$nin": exclude_ids}}
        if status:
            query["status"] = status
        if mode:
            query["mode"] = mode
        for field, value in (("product_name", product_name), ("test_type", test_type)):
            if value:
                case_ids = self._collection().distinct("id", {field: value})
                query.setdefault("$and", []).append({"$or": [
                    {field: value},
                    {field: {"$in": [None, ""]}, "case_id": {"$in": case_ids}},
                ]})
        if search and search.strip():
            query["$or"] = [
                {field: {"$regex": re.escape(search.strip()), "$options": "i"}}
                for field in ("case_name", "product_name", "test_type", "device_ip")
            ]
        cursor = (
            self._history().find(query, {"events": 0})
            .sort([("created_at", -1), ("_id", -1)])
            .skip(offset)
            .limit(limit)
        )
        rows = list(cursor)
        self._fill_execution_labels(rows)
        return [ExecutionSummary(**row) for row in rows]

    def get_execution(self, owner_id: str, run_id: str) -> TestExecutionRunResponse | None:
        document = self._history().find_one({"_id": run_id, "owner_id": owner_id})
        return TestExecutionRunResponse(**document) if document else None

    def _database(self):
        if mongodb.client is None and not mongodb.connect():
            raise RuntimeError("Test case database connection failed")

        return mongodb.get_database(TEST_CASE_DB_NAME)

    def _collection(self):
        collection = self._database()[TEST_CASE_COLLECTION_NAME]
        if not self._indexes_ready:
            collection.create_index("id", unique=True)
            collection.create_index([("product_id", 1), ("test_type", 1), ("updated_at", -1)])
            collection.create_index("status")
            self._catalog_collection().create_index("product_id", unique=True)
            self._catalog_collection().create_index("types.test_type")
            self._indexes_ready = True
        return collection

    def _catalog_collection(self):
        return self._database()[TEST_CASE_CATALOG_COLLECTION_NAME]

    def _from_doc(self, doc: dict[str, Any] | None) -> TestCase | None:
        if doc is None:
            return None
        doc.pop("_id", None)
        return TestCase(**doc)

    def _product_from_doc(self, doc: dict[str, Any] | None) -> TestProduct | None:
        if doc is None:
            return None
        doc.pop("_id", None)
        return TestProduct(
            product_id=doc["product_id"],
            product_name=doc["product_name"],
            created_at=doc_datetime(doc.get("created_at")),
            updated_at=doc_datetime(doc.get("updated_at")),
        )

    def list_products(self) -> list[TestProduct]:
        cursor = self._catalog_collection().find({}, {"_id": 0}).sort("product_name", 1)
        products: list[TestProduct] = []
        for item in cursor:
            products.append(
                TestProduct(
                    product_id=item["product_id"],
                    product_name=item["product_name"],
                    created_at=doc_datetime(item.get("created_at")),
                    updated_at=doc_datetime(item.get("updated_at")),
                )
            )
        return products

    def get_product(self, product_id: str) -> TestProduct | None:
        return self._product_from_doc(self._catalog_collection().find_one({"product_id": product_id}, {"_id": 0}))

    def create_product(self, payload: TestProductCreate) -> TestProduct:
        now = datetime.now(timezone.utc)
        existing = self.get_product(payload.product_id)
        if existing is None:
            self._catalog_collection().insert_one(
                {
                    "product_id": payload.product_id,
                    "product_name": payload.product_name,
                    "types": [],
                    "created_at": now,
                    "updated_at": now,
                }
            )
        else:
            self._catalog_collection().update_one(
                {"product_id": payload.product_id},
                {"$set": {"product_name": payload.product_name, "updated_at": now}},
            )
        product = self.get_product(payload.product_id)
        if product is None:
            raise RuntimeError("Product catalog write failed")
        return product

    def list_types(self, product_id: str) -> list[TestType]:
        product = self._catalog_collection().find_one({"product_id": product_id}, {"_id": 0, "types": 1})
        if product is None:
            return []
        types = product.get("types") or []
        return [
            TestType(
                product_id=product_id,
                test_type=item["test_type"],
                created_at=doc_datetime(item.get("created_at")),
                updated_at=doc_datetime(item.get("updated_at")),
            )
            for item in sorted(types, key=lambda value: value.get("test_type", ""))
        ]

    def create_type(self, product_id: str, payload: TestTypeCreate) -> TestType | None:
        product = self.get_product(product_id)
        if product is None:
            return None

        now = datetime.now(timezone.utc)
        existing = self._catalog_collection().find_one(
            {"product_id": product_id, "types.test_type": payload.test_type},
            {"_id": 0},
        )
        if existing is None:
            self._catalog_collection().update_one(
                {"product_id": product_id},
                {
                    "$push": {
                        "types": {
                            "test_type": payload.test_type,
                            "created_at": now,
                            "updated_at": now,
                        }
                    },
                    "$set": {"updated_at": now},
                },
            )
        return TestType(product_id=product_id, test_type=payload.test_type, created_at=now, updated_at=now)

    def rename_product(self, product_id: str, name: str) -> bool:
        now = datetime.now(timezone.utc)
        result = self._catalog_collection().update_one(
            {"product_id": product_id},
            {"$set": {"product_name": name, "updated_at": now}},
        )
        if not result.matched_count:
            return False
        self._collection().update_many(
            {"product_id": product_id, "product_name": {"$ne": name}, "status": {"$ne": "archived"}},
            {"$set": {"product_name": name, "updated_at": now}, "$inc": {"revision": 1}},
        )
        return True

    def rename_type(self, product_id: str, old: str, new: str) -> bool:
        now = datetime.now(timezone.utc)
        result = self._catalog_collection().update_one(
            {"product_id": product_id, "types.test_type": old,
             "types": {"$not": {"$elemMatch": {"test_type": new}}}},
            {"$set": {"types.$.test_type": new, "types.$.updated_at": now, "updated_at": now}},
        )
        if not result.matched_count:
            return False
        self._collection().update_many(
            {"product_id": product_id, "test_type": old, "status": {"$ne": "archived"}},
            {"$set": {"test_type": new, "updated_at": now}, "$inc": {"revision": 1}},
        )
        return True

    def delete_empty_product(self, product_id: str) -> bool:
        if self._collection().find_one({"product_id": product_id, "status": {"$ne": "archived"}}):
            return False
        result = self._catalog_collection().delete_one({"product_id": product_id, "types": {"$size": 0}})
        return bool(result.deleted_count)

    def delete_empty_type(self, product_id: str, test_type: str) -> bool:
        if self._collection().find_one(
            {"product_id": product_id, "test_type": test_type, "status": {"$ne": "archived"}}
        ):
            return False
        result = self._catalog_collection().update_one(
            {"product_id": product_id, "types.test_type": test_type},
            {"$pull": {"types": {"test_type": test_type}}, "$set": {"updated_at": datetime.now(timezone.utc)}},
        )
        return bool(result.modified_count)

    def list_cases(
        self,
        *,
        product_id: str | None = None,
        test_type: str | None = None,
        include_archived: bool = False,
    ) -> list[TestCase]:
        query: dict[str, Any] = {}
        if not include_archived:
            query["status"] = {"$ne": "archived"}
        if product_id:
            query["product_id"] = product_id
        if test_type:
            query["test_type"] = test_type

        cursor = self._collection().find(query, {"_id": 0}).sort("updated_at", -1)
        return [TestCase(**item) for item in cursor]

    def get_case(self, case_id: str) -> TestCase | None:
        return self._from_doc(self._collection().find_one({"id": case_id}, {"_id": 0}))

    def create_case(self, payload: TestCaseCreate) -> TestCase:
        product = self.get_product(payload.product_id)
        if product is None:
            product = self.create_product(TestProductCreate(product_id=payload.product_id, product_name=payload.product_name))
        payload = payload.model_copy(update={"product_name": product.product_name})
        self.create_type(payload.product_id, TestTypeCreate(test_type=payload.test_type))
        test_case = TestCase(**dump_model(payload))
        self._collection().insert_one(dump_model(test_case))
        return test_case

    def update_case(self, case_id: str, payload: TestCaseUpdate) -> TestCase | None:
        current = self.get_case(case_id)
        if current is None:
            return None

        update_data = dump_model(payload, exclude_unset=True)
        update_data["revision"] = current.revision + 1
        update_data["updated_at"] = datetime.now(timezone.utc)
        self._collection().update_one({"id": case_id}, {"$set": update_data})
        return self.get_case(case_id)

    def archive_case(self, case_id: str) -> TestCase | None:
        current = self.get_case(case_id)
        if current is None:
            return None
        self._collection().update_one(
            {"id": case_id},
            {
                "$set": {
                    "status": "archived",
                    "revision": current.revision + 1,
                    "updated_at": datetime.now(timezone.utc),
                }
            },
        )
        return self.get_case(case_id)


test_case_repository = TestCaseRepository()
