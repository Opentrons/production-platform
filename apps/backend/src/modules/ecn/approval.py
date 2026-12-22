from __future__ import annotations

import os

import httpx
from pydantic import BaseModel, Field

from core.persistence import get_message_database
from modules.ecn.definition import normalize_ecn_number
from modules.ecn.models import NOT_CREATED, EcnRecord


STATUS_URL = "https://opentrons.natappvip.cc/apps/online-approval/api/v1/external/ecn-status"
SNAPSHOT = {"_id": "current"}


class ApprovalItem(BaseModel):
    ecnNumber: str = Field(min_length=1, max_length=160)
    status: str = Field(min_length=1)
    statusName: str = Field(min_length=1)


class ApprovalResponse(BaseModel):
    total: int = Field(strict=True, ge=0)
    items: list[ApprovalItem]


def _number(record: EcnRecord) -> str:
    return (record.ecn_number or normalize_ecn_number(record.form_number)).strip().upper()


def _key(number: str) -> str:
    return number.strip().upper().replace("%", "%25").replace(".", "%2E").replace("$", "%24")


def _query(number: str | None) -> dict[str, str]:
    key = os.environ.get("ECN_STATUS_API_KEY", "").strip()
    if not key:
        raise ValueError("ECN approval API is not configured")
    response = httpx.get(
        STATUS_URL, headers={"X-ECN-API-Key": key}, params={"ecnNumber": number} if number else None,
        timeout=20, follow_redirects=False,
    )
    if response.status_code != 200:
        raise ValueError("ECN approval request failed")
    payload = ApprovalResponse.model_validate_json(response.content)
    statuses = {}
    for item in payload.items:
        item_key = _key(item.ecnNumber)
        if not item_key or not item.status.strip() or not item.statusName.strip() or (number and item_key != _key(number)):
            raise ValueError("Invalid ECN approval item")
        statuses[item_key] = item.statusName.strip()
    if payload.total != len(payload.items) or len(statuses) != payload.total:
        raise ValueError("Invalid ECN approval total")
    return statuses


def refresh_approvals(record: EcnRecord | None = None) -> dict:
    number = _number(record) if record else None
    if number == "":
        return {"approval_status": NOT_CREATED}
    try:
        statuses = _query(number)
    except (httpx.HTTPError, ValueError):
        statuses = None
    failed = statuses is None
    if number:
        key = _key(number)
        changes = {f"errors.{key}": failed}
        status = "Error" if failed else statuses.get(key, NOT_CREATED)
        if not failed:
            changes[f"statuses.{key}"] = status
        result = {"approval_status": status}
    else:
        changes = {"failed": failed, "errors": {}}
        if not failed:
            changes["statuses"] = statuses
        result = {"failed": failed}
    get_message_database()["ecn_approvals"].update_one(SNAPSHOT, {"$set": changes}, upsert=True)
    return result


def populate_approvals(records: list[EcnRecord]) -> None:
    snapshot = get_message_database()["ecn_approvals"].find_one(SNAPSHOT) or {}
    for record in records:
        key = _key(_number(record))
        if key and snapshot.get("errors", {}).get(key, snapshot.get("failed", False)):
            record.approval_status = "Error"
        else:
            status = snapshot.get("statuses", {}).get(key)
            record.approval_status = NOT_CREATED if status in (None, "Undefined") else status
