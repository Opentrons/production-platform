import csv
import io
import os
from datetime import datetime, timezone
from threading import Lock
from uuid import uuid4

from fastapi import HTTPException

from core.google import GoogleDriver
from core.persistence import get_document_collection
from modules.uploads.handler.uploaders.robot_parallelism import PARALLELISM_TARGETS, parse_parallelism_rows


COLLECTION = "parallelism_history"
POINTS = {"z_leveling_test": 13, "ch8_leveling_test": 4, "ch96_leveling_test": 10, "gripper_leveling_test": 3}
ACTIVE = {"queued", "running", "waiting_adjustment", "paused", "cancelling"}
UPLOAD_LOCK = Lock()


def collection():
    return get_document_collection(COLLECTION)


def initialize():
    records = collection()
    records.create_index("id", unique=True)
    records.create_index("started_at")
    records.create_index([("active", -1), ("started_at", -1)])
    records.create_index([("robot_sn", 1), ("simulated", 1)])
    records.create_index([("device_id", 1), ("job_id", 1)])


def now():
    return datetime.now(timezone.utc).isoformat()


def snapshot(payload):
    active = payload["status"] in ACTIVE
    result = payload.get("result") or {}
    report = payload.get("report_csv")
    return {
        "status": payload["status"], "active": active, "result": result,
        "point_index": payload.get("point_index", 0), "total_points": payload.get("total_points", 0),
        "measured": len(result.get("measurements") or []), "passed": result.get("passed"),
        "error": payload.get("error", ""), "finished_at": None if active else now(),
        "report_csv": report if isinstance(report, str) and len(report) <= 500000 else "",
    }


def start(controller, request, payload):
    identity = f"{int(request.simulated)}:{request.test}:{request.robot_sn}"
    document = {
        "id": uuid4().hex, "job_id": payload["job_id"], "started_at": now(),
        **request.model_dump(mode="json"),
        "ip": controller["ip"], "alias": controller.get("alias"), **snapshot(payload),
    }
    collection().update_one({"_id": identity}, {"$set": document}, upsert=True)


def update(device_id, payload):
    collection().update_one(
        {"device_id": device_id, "job_id": payload["job_id"], "active": True},
        {"$set": snapshot(payload)},
    )


def pending():
    return list(collection().find({"active": True}, {"id": 1, "job_id": 1, "ip": 1, "device_id": 1, "started_at": 1}))


def interrupted(record_id):
    collection().update_one({"id": record_id, "active": True}, {"$set": {
        "active": False, "status": "failed", "finished_at": now(), "error": "Controller job unavailable",
    }})


def page(number, size, running):
    records = collection()
    query = {"active": True} if running else {}
    items = records.find(query, {"_id": 0, "result": 0, "report_csv": 0})
    items = items.sort("started_at", -1).skip((number - 1) * size).limit(size)
    return {"items": list(items), "total": records.count_documents(query)}


def get(record_id):
    record = collection().find_one({"id": record_id}, {"_id": 0})
    if not record:
        raise HTTPException(404, "Test record not found or replaced")
    return record


def section(record):
    test = record["test"]
    if (record["status"] != "succeeded" or not record["report_csv"]
            or record["measured"] != POINTS[test] or not isinstance(record["passed"], bool)):
        return None
    try:
        rows = list(csv.reader(io.StringIO(record["report_csv"], newline=""), strict=True))
    except csv.Error:
        return None
    for row in rows:
        if row[:2] == ["START_TIME", "ROBOT_SN"] or row[1:2] == [record["robot_sn"]]:
            while row and row[-1] == "":
                row.pop()
    starts = [index for index, row in enumerate(rows) if row[1:3] == ["TEST", test]]
    if len(starts) != 1 or starts[0] + 2 >= len(rows):
        return None
    start = starts[0]
    block = rows[start:start + 3]
    if block[2][1:2] != [record["robot_sn"]] or block[2][-1] != ("PASS" if record["passed"] else "FAIL"):
        return None
    if not any(row[1:3] == ["robot", record["robot_sn"]] for row in rows):
        return None
    if not any(row[:3] == ["0", test, block[2][-1]] for row in rows):
        return None
    try:
        parse_parallelism_rows(block, record["robot_sn"], required=(test,))
    except ValueError:
        return None
    return rows, block


def summary(record):
    group = {"robot_sn": record["robot_sn"], "simulated": record["simulated"]}
    records = collection().find(group, {"result": 0}).sort("started_at", -1)
    header = []
    blocks = {}
    versions = {}
    for item in records:
        parsed = section(item)
        if not parsed:
            continue
        rows, block = parsed
        if not header:
            for row in rows:
                if len(row) > 2 and row[1] == "TEST" and row[2]:
                    break
                header.append(row)
        blocks[item["test"]] = block
        versions[item["test"]] = item["id"]
        if "gantry_leveling_test" not in blocks:
            for index, row in enumerate(rows):
                if row[1:3] == ["TEST", "gantry_leveling_test"] and index + 2 < len(rows):
                    data = rows[index + 2]
                    if data[1:2] == [record["robot_sn"]] and data[-1] in ("PASS", "FAIL"):
                        blocks["gantry_leveling_test"] = rows[index:index + 3]
                    break
    statuses = {name: block[2][-1] for name, block in blocks.items()}
    names = ("gantry_leveling_test", *PARALLELISM_TARGETS)
    required = set(PARALLELISM_TARGETS)
    if any(row[1:2] == ["gantry_leveling_test"] for row in header):
        required.add("gantry_leveling_test")
    overall = "FAIL" if "FAIL" in statuses.values() else "PASS" if required <= blocks.keys() else "PENDING"
    for row in header:
        if len(row) >= 3 and row[0] == "0":
            if row[1] in names:
                row[2] = statuses.get(row[1], "NOT_RUN")
            elif row[1] == "overall-result":
                row[2] = overall
    rows = header + [row for name in names for row in blocks.get(name, [])]
    ready = len(versions) == len(PARALLELISM_TARGETS)
    output = io.StringIO(newline="")
    csv.writer(output).writerows(rows)
    return output.getvalue(), versions, ready


def drive_key(record):
    return f"{int(record['simulated'])}:{record['robot_sn']}"


def detail(record_id):
    record = get(record_id)
    content, versions, ready = summary(record)
    record["has_original"] = bool(record.pop("report_csv"))
    record["has_summary"] = bool(content)
    record["completed_sections"] = list(versions)
    record["upload_ready"] = ready
    upload = get_document_collection("parallelism_drive").find_one({"_id": drive_key(record)})
    if ready and upload and upload["versions"] == versions:
        record["drive_url"] = f"https://drive.google.com/file/d/{upload['file_id']}/view"
    return record


def filename(record):
    serial = "".join(char if char.isalnum() or char in "-_" else "_" for char in record["robot_sn"])
    prefix = "SIM-" if record["simulated"] else ""
    return f"{prefix}{serial}-leveling-report.csv"


def upload(record_id):
    with UPLOAD_LOCK:
        record = get(record_id)
        content, versions, ready = summary(record)
        if not ready:
            raise HTTPException(409, "All four test sections must have complete results")
        uploads = get_document_collection("parallelism_drive")
        selector = {"_id": drive_key(record)}
        previous = uploads.find_one(selector) or {}
        file_id = previous.get("file_id", "")
        if not file_id or previous.get("versions") != versions:
            try:
                file_id = GoogleDriver(allow_interactive_auth=False).upload_csv(
                    filename(record), content.encode("utf-8"), os.getenv("PARALLELISM_DRIVE_FOLDER_ID", ""), file_id,
                )
            except Exception as exc:
                raise HTTPException(502, "Google Drive upload failed") from exc
            uploads.update_one(selector, {"$set": {"file_id": file_id, "versions": versions}}, upsert=True)
        return {"drive_url": f"https://drive.google.com/file/d/{file_id}/view"}
