from __future__ import annotations

from datetime import datetime, timezone
from hashlib import sha256
import re
from threading import RLock
from time import monotonic
from typing import Any
from uuid import uuid4

import requests
from bson import ObjectId

import core.config as setting
from core.database import mongodb
from modules.duro.runtime import duro_service
from modules.duro.version_settings import apply_catalog_settings
from modules.robots.api_client.client import OpentronsApiError, OpentronsHttpClient
from modules.robots.files.ssh_client import OpentronsSshClient
from modules.robots.identity import normalize_serial, resolve_robot_serial
from modules.robots.version_ssh import read_version_snapshot, snapshot_instruments


TEST_VERSION_PATH = "/data/.hardware-testing-description"
TEST_VERSION_COMMAND = f"cat {TEST_VERSION_PATH} 2>/dev/null || true"
ROBOT_SERIAL_SSH_COMMAND = "cat /var/serial 2>/dev/null || true"
ROBOT_SUBSYSTEMS = ("gantry_x", "gantry_y", "head", "rear_panel")
Z_STAGE_TEST = "1. Z STAGE SUBASSEMBLY TEST"
MANUAL_TEST_PREFIX = "manual:"
OPENTRONS_GITHUB_REPO = "Opentrons/opentrons"

PRODUCTS: tuple[dict[str, Any], ...] = (
    {
        "key": "robot",
        "label": "Robot（机器人）",
        "test_names": [
            Z_STAGE_TEST,
            "2. DIAGNOSTICS & SERIAL NUMBER PROGRAMMING",
            "3. DIAGNOSTICS FINISHED",
            "4. TESTS USING JOGGING SCRIPT",
            "5. GANTRY STRESS TEST",
            "6. XY BELT CALIBRATION",
            "7. SOFTWARE UPDATE",
            "8. QC PROTOCOL",
            "9. SHIPPING FIRMWARE",
        ],
    },
    {
        "key": "pipette_single_channel",
        "label": "Pipette Single Channel（单通道）",
        "test_names": [
            "1. CURRENT & SPEED TEST",
            "2. DIAGNOSTICS",
            "3. GRAVIMETRIC TEST",
            "4. SHIPPING FIRMWARE",
        ],
    },
    {
        "key": "pipette_8_channels",
        "label": "Pipette 8 Channels（8 通道）",
        "test_names": [
            "1. CURRENT & SPEED TEST",
            "2. DIAGNOSTICS",
            "3. GRAVIMETRIC TEST",
            "4. SHIPPING FIRMWARE",
        ],
    },
    {
        "key": "pipette_96_channels_200ul",
        "label": "Pipette 96 Channels 200 µL",
        "test_names": [
            "1. DIAGNOSTICS AND SERIAL NUMBER TOUCHPOINT",
            "2. DROPOUT & PROTOCOL TEST TOUCHPOINT",
            "3. PHOTOMETRIC TOUCHPOINT",
            "4. GRAVIMETRIC TOUCHPOINT",
            "5. PREHEATING TOUCHPOINT",
            "6. BASELINE & DILUENT FILLING TOUCHPOINT",
            "7. SHIPPING FIRMWARE TOUCHPOINT",
        ],
    },
    {
        "key": "pipette_96_channels_1000ul",
        "label": "Pipette 96 Channels 1000 µL",
        "test_names": [
            "1. DIAGNOSTICS AND SERIAL NUMBER TOUCHPOINT",
            "2. PROTOCOL TEST",
            "3. PHOTOMETRIC TOUCHPOINT",
            "4. GRAVIMETRIC TOUCHPOINT",
            "5. SHIPPING FIRMWARE TOUCHPOINT",
        ],
    },
    {
        "key": "gripper",
        "label": "Gripper",
        "test_names": [
            "1. DIAGNOSTICS SOFTWARE FIRMWARE",
            "2. QC PROTOCOL",
            "3. SHIPPING SOFTWARE FIRMWARE",
        ],
    },
)

_PRODUCT_BY_KEY = {str(product["key"]): product for product in PRODUCTS}
_PERSIST_LOCK = RLock()
_PENDING_CAPTURES: dict[str, tuple[float, str, dict[str, Any]]] = {}
_CAPTURE_TTL_SECONDS = 600
_COMMIT_ID_CACHE: dict[str, str | None] = {}


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _record(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _text(value: Any, fallback: str = "") -> str:
    if isinstance(value, str):
        text = value.replace("\x00", "").strip()
        return text or fallback
    if isinstance(value, (int, float, bool)):
        return str(value)
    return fallback


def _boolean(value: Any) -> bool | None:
    if isinstance(value, bool):
        return value
    if value in (1, "true", "True"):
        return True
    if value in (0, "false", "False"):
        return False
    return None


def _items(payload: Any) -> list[dict[str, Any]]:
    if isinstance(payload, dict):
        payload = payload.get("data", payload)
    if not isinstance(payload, list):
        return []
    return [item for item in payload if isinstance(item, dict)]


def _read_test_version(ip: str) -> str:
    """Read robot test version the same way Device Control version query does.

    Prefer SSH `cat` of `/data/.hardware-testing-description` (same source as
    device management / get_ot3_version). Missing or empty content becomes N/A.
    """

    try:
        exit_code, stdout, _stderr = OpentronsSshClient(ip).exec_command(
            TEST_VERSION_COMMAND,
            timeout=15,
        )
        if exit_code == 0:
            value = _normalize_test_version(_text(stdout))
            if value and "file not found" not in value.casefold():
                return value
    except Exception:
        pass

    try:
        value = _normalize_test_version(_text(OpentronsSshClient(ip).read_text(TEST_VERSION_PATH)))
        if value and "file not found" not in value.casefold():
            return value
    except Exception:
        pass
    return "N/A"


def _normalize_test_version(value: Any) -> str:
    text = _text(value)
    if not text:
        return ""
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    if not lines:
        return ""
    candidates = [
        line
        for line in lines
        if line.casefold() not in {"serial", "sn", "barcode"}
    ]
    candidates = candidates or lines
    for line in candidates:
        if _extract_test_commit_ref(line):
            return _clean_test_version_line(line)
    return _clean_test_version_line(candidates[-1] if len(candidates) > 1 else candidates[0])


def _clean_test_version_line(value: str) -> str:
    text = value.strip().rstrip(",;")
    label_match = re.match(
        r"^(?:test\s+version|version|scripts?|tag|branch|commit(?:\s+hash)?|hash|sha)\s*[:=：]\s*(.+)$",
        text,
        flags=re.IGNORECASE,
    )
    if label_match:
        return label_match.group(1).strip().rstrip(",;")
    return text


def _extract_test_commit_ref(value: Any) -> str:
    text = _normalize_test_version(value) if "\n" in str(value or "") else _text(value)
    if not text or text.upper() == "N/A":
        return ""
    github_match = re.search(r"/(?:tree|commit)/([^\s?#]+)", text, flags=re.IGNORECASE)
    if github_match:
        return github_match.group(1).rstrip("/")
    build_sha = re.search(r"_g([0-9a-f]{7,40})(?:-|$)", text, flags=re.IGNORECASE)
    if build_sha:
        return build_sha.group(1).lower()
    sha_match = re.search(r"\b[0-9a-f]{7,40}\b", text, flags=re.IGNORECASE)
    if sha_match:
        return sha_match.group(0)
    label_match = re.search(
        r"(?:test\s+version|version|scripts?|tag|branch|commit(?:\s+hash)?|hash|sha)\s*[:=：]\s*([^\s,;]+)",
        text,
        flags=re.IGNORECASE,
    )
    if label_match:
        return label_match.group(1).rstrip("/")
    token = text.split()[0].strip().rstrip("/")
    if re.search(r"[A-Za-z]", token) and re.search(r"[.-]", token):
        return token
    return ""


def _resolve_test_commit_id(ref: str) -> str | None:
    text = str(ref or "").strip()
    if not text or text.lower().endswith(".py"):
        return None
    if re.fullmatch(r"[0-9a-f]{40}", text, flags=re.IGNORECASE):
        return text.lower()
    with _PERSIST_LOCK:
        if text in _COMMIT_ID_CACHE:
            return _COMMIT_ID_CACHE[text]

    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "production-scripts-version-records",
    }
    token = _text(getattr(setting, "GITHUB_TOKEN", "")) or ""
    try:
        import os

        token = token or os.getenv("GITHUB_TOKEN", "").strip() or os.getenv("GH_TOKEN", "").strip()
        if token:
            headers["Authorization"] = f"Bearer {token}"
        response = requests.get(
            f"https://api.github.com/repos/{OPENTRONS_GITHUB_REPO}/commits",
            params={"sha": text, "per_page": 1},
            headers=headers,
            timeout=15,
        )
        if response.status_code != 200:
            commit_id = None
        else:
            payload = response.json()
            commit_id = (
                str(payload[0].get("sha") or "").strip().lower()
                if isinstance(payload, list) and payload and isinstance(payload[0], dict)
                else None
            )
    except (requests.RequestException, ValueError, TypeError, IndexError, KeyError):
        commit_id = None

    with _PERSIST_LOCK:
        _COMMIT_ID_CACHE[text] = commit_id
    return commit_id


def _test_commit_fields(test_version: Any, *, stored_ref: str = "", stored_id: str = "") -> dict[str, str]:
    normalized = _normalize_test_version(test_version) or "N/A"
    commit_ref = _extract_test_commit_ref(normalized) or stored_ref
    commit_id = stored_id if re.fullmatch(r"[0-9a-fA-F]{7,40}", stored_id) else ""
    if not commit_id and commit_ref:
        commit_id = _resolve_test_commit_id(commit_ref) or ""
        if not commit_id and re.fullmatch(r"[0-9a-fA-F]{7,40}", commit_ref):
            commit_id = commit_ref.lower()
    return {
        "test_version": normalized,
        "test_commit_hash": commit_ref,
        "test_commit_id": commit_id,
    }


def _read_robot_serial_ssh(ip: str) -> str:
    """Fallback serial read used by device barcode / device-info flows."""

    try:
        exit_code, stdout, _stderr = OpentronsSshClient(ip).exec_command(
            ROBOT_SERIAL_SSH_COMMAND,
            timeout=15,
        )
        if exit_code == 0:
            return _text(stdout.splitlines()[0] if stdout.strip() else "")
    except Exception:
        pass
    return ""


def _resolve_robot_barcode(ip: str, health: dict[str, Any], update_health: dict[str, Any]) -> str:
    """Resolve robot barcode like Device Info / barcode provision, else N/A."""

    barcode = resolve_robot_serial(health, update_health) or ""
    if not barcode:
        barcode = _read_robot_serial_ssh(ip)
    return barcode or "N/A"


def _http_client(ip: str, port: int) -> OpentronsHttpClient:
    return OpentronsHttpClient(ip, port)


def _normalize_subsystem(item: dict[str, Any], name: str) -> dict[str, Any]:
    return {
        "name": name,
        "firmware_version": _text(
            item.get("current_fw_version", item.get("currentFwVersion")),
            "N/A",
        ),
        "next_firmware_version": _text(
            item.get("next_fw_version", item.get("nextFwVersion")),
            "N/A",
        ),
        "revision": _text(item.get("revision"), "N/A"),
        "ok": _boolean(item.get("ok")),
        "fw_update_needed": _boolean(
            item.get("fw_update_needed", item.get("fwUpdateNeeded"))
        ),
    }


class VersionHttpUnavailable(RuntimeError):
    pass


def _check_http_response(payload: Any) -> Any:
    response = _record(payload)
    status = _text(response.get("status", payload)).lower().replace(" ", "_")
    if response.get("busy") is True or status in {"busy", "shutting_down", "shutdown", "shut_down"}:
        raise VersionHttpUnavailable("Flex HTTP 服务繁忙或正在关闭")
    return payload


def _collect_robot_versions(
    ip: str,
    port: int,
    *,
    require_barcode: bool = True,
    use_ssh: bool = False,
) -> dict[str, Any]:
    if use_ssh:
        health = read_version_snapshot(ip, instrument=False)
        subsystem_by_name = health["nodes"]
        if not any(
            subsystem_by_name.get(name, {}).get("current_fw_version") is not None
            for name in ROBOT_SUBSYSTEMS
        ):
            raise RuntimeError("SSH 未读到 Robot 固件版本")
        barcode = _text(health.get("barcode"), "N/A")
    else:
        client = _http_client(ip, port)
        health = _record(_check_http_response(client.get_health()))
        subsystem_items = _items(_check_http_response(client.request("GET", "/subsystems/status")))
        subsystem_by_name = {_text(item.get("name")): item for item in subsystem_items}
        try:
            update_health = _record(client.get_update_server_health())
        except Exception:
            update_health = {}
        barcode = _resolve_robot_barcode(ip, health, update_health)
    if require_barcode and barcode == "N/A":
        raise RuntimeError("设备未返回 Robot 条码")

    return {
        "barcode": barcode,
        "test_version": _normalize_test_version(health["test_version"]) if use_ssh else _read_test_version(ip),
        "robot": {
            "name": _text(health.get("name"), "N/A"),
            "model": _text(health.get("robot_model", health.get("robotModel")), "N/A"),
            "api_version": _text(health.get("api_version"), "N/A"),
            "system_version": _text(health.get("system_version"), "N/A"),
        },
        "subsystems": [
            _normalize_subsystem(subsystem_by_name.get(name, {}), name)
            for name in ROBOT_SUBSYSTEMS
        ],
    }


def _instrument_matches(product_key: str, item: dict[str, Any]) -> bool:
    instrument_type = _text(item.get("instrumentType", item.get("instrument_type"))).lower()
    model = _text(
        item.get("instrumentName", item.get("instrumentModel", item.get("instrument_model")))
    ).lower()
    data = _record(item.get("data"))
    channels = data.get("channels", item.get("channels"))
    max_volume = data.get("max_volume", data.get("maxVolume", item.get("max_volume")))

    if product_key == "gripper":
        return "gripper" in instrument_type or "gripper" in model
    if "pipette" not in instrument_type and "pipette" not in model:
        return False

    try:
        channel_count = int(channels)
    except (TypeError, ValueError):
        channel_count = 0
    try:
        maximum_volume = float(max_volume)
    except (TypeError, ValueError):
        maximum_volume = 0

    if product_key == "pipette_single_channel":
        return channel_count == 1 or "single" in model
    if product_key == "pipette_8_channels":
        return channel_count == 8 or "8channel" in model or "8_channel" in model
    if product_key == "pipette_96_channels_200ul":
        return channel_count == 96 and ("p200" in model or 0 < maximum_volume <= 200)
    if product_key == "pipette_96_channels_1000ul":
        return channel_count == 96 and ("p1000" in model or maximum_volume > 200)
    return False


def _collect_instrument_versions(
    ip: str, port: int, product_key: str, *, use_ssh: bool = False,
) -> dict[str, Any]:
    if use_ssh:
        health = read_version_snapshot(ip, instrument=True)
        instruments = snapshot_instruments(health)
    else:
        client = _http_client(ip, port)
        instruments = _items(_check_http_response(client.get_instruments()))
    instrument = next(
        (item for item in instruments if _instrument_matches(product_key, item)),
        None,
    )
    if instrument is None:
        raise RuntimeError(f"当前设备未检测到 {_PRODUCT_BY_KEY[product_key]['label']}")

    barcode = _text(
        instrument.get("serialNumber", instrument.get("serial_number", instrument.get("id"))),
        "N/A",
    )

    if use_ssh:
        if instrument.get("firmwareVersion") is None:
            raise RuntimeError(f"SSH 未读到 {instrument['subsystem']} 固件版本")
    else:
        health = _record(_check_http_response(client.get_health()))

    return {
        "barcode": barcode or "N/A",
        "test_version": _normalize_test_version(health["test_version"]) if use_ssh else _read_test_version(ip),
        "robot": {
            "name": _text(health.get("name"), "N/A"),
            "model": _text(health.get("robot_model", health.get("robotModel")), "N/A"),
            "api_version": _text(health.get("api_version"), "N/A"),
            "system_version": _text(health.get("system_version"), "N/A"),
        },
        "instrument": {
            "name": _text(
                instrument.get("instrumentName", instrument.get("name")),
                "N/A",
            ),
            "model": _text(
                instrument.get("instrumentModel", instrument.get("model")),
                "N/A",
            ),
            "type": _text(
                instrument.get("instrumentType", instrument.get("instrument_type")),
                "N/A",
            ),
            "mount": _text(instrument.get("mount"), "N/A"),
            "subsystem": _text(instrument.get("subsystem"), "N/A"),
            "firmware_version": _text(
                instrument.get("firmwareVersion", instrument.get("firmware_version")),
                "N/A",
            ),
            "ok": _boolean(instrument.get("ok")),
        },
    }


def _simulated_versions(ip: str, port: int, product_key: str) -> dict[str, Any]:
    from modules.system import simulating_seed

    robot = simulating_seed.find_fake_robot(ip, port) or {}
    firmware_version = _text(robot.get("fw_version"), "69")
    if product_key == "robot":
        revisions = {
            "gantry_x": "C2.0",
            "gantry_y": "C2.0",
            "head": "C2.0",
            "rear_panel": "D1.0",
        }
        return {
            "barcode": _text(robot.get("serial_number"), "SIM-ROBOT-0001"),
            "test_version": "SIM-TEST-1.0",
            "robot": {
                "name": _text(robot.get("name"), "SIM-FLEX"),
                "model": _text(robot.get("robot_model"), "OT-3 Standard"),
                "api_version": _text(robot.get("api_version"), "N/A"),
                "system_version": _text(robot.get("version"), "N/A"),
            },
            "subsystems": [
                {
                    "name": name,
                    "firmware_version": firmware_version,
                    "next_firmware_version": firmware_version,
                    "revision": revisions[name],
                    "ok": True,
                    "fw_update_needed": False,
                }
                for name in ROBOT_SUBSYSTEMS
            ],
        }

    simulated_barcodes = {
        "pipette_single_channel": "SIM-P1-0001",
        "pipette_8_channels": "SIM-P8-0001",
        "pipette_96_channels_200ul": "SIM-P96-200-0001",
        "pipette_96_channels_1000ul": "SIM-P96-1000-0001",
        "gripper": "SIM-GRIPPER-0001",
    }
    return {
        "barcode": simulated_barcodes[product_key],
        "test_version": "SIM-TEST-1.0",
        "robot": {
            "name": _text(robot.get("name"), "SIM-FLEX"),
            "model": _text(robot.get("robot_model"), "OT-3 Standard"),
            "api_version": _text(robot.get("api_version"), "N/A"),
            "system_version": _text(robot.get("version"), "N/A"),
        },
        "instrument": {
            "name": str(_PRODUCT_BY_KEY[product_key]["label"]),
            "model": product_key,
            "type": "gripper" if product_key == "gripper" else "pipette",
            "mount": "extension" if product_key == "gripper" else "left",
            "subsystem": "gripper" if product_key == "gripper" else "pipette_left",
            "firmware_version": firmware_version,
            "ok": True,
        },
    }


def _collect_versions(
    ip: str,
    port: int,
    product_key: str,
    *,
    require_barcode: bool = True,
    use_ssh: bool = False,
) -> dict[str, Any]:
    try:
        if product_key == "robot":
            return _collect_robot_versions(ip, port, require_barcode=require_barcode, use_ssh=use_ssh)
        return _collect_instrument_versions(ip, port, product_key, use_ssh=use_ssh)
    except OpentronsApiError as exc:
        if exc.status_code is None or exc.status_code in {408, 409, 423, 429} or exc.status_code >= 500:
            raise VersionHttpUnavailable("Flex HTTP 服务不可用或繁忙") from exc
        raise


def _get_collection():
    """Version history is always persisted in MongoDB."""
    if mongodb.client is None and not mongodb.connect():
        raise RuntimeError("MongoDB 连接失败，无法保存版本读取记录")
    return mongodb.get_database(setting.MESSAGE_COLLECTION)[
        setting.ROBOT_VERSION_RECORD_COLLECTION
    ]


def _get_rule_collection():
    if mongodb.client is None and not mongodb.connect():
        raise RuntimeError("MongoDB 连接失败，无法保存版本对比规则")
    collection = mongodb.get_database(setting.MESSAGE_COLLECTION)[
        setting.ROBOT_VERSION_COMPARISON_RULE_COLLECTION
    ]
    collection.create_index([("product_type", 1), ("duro_parent_id", 1)])
    collection.create_index([("updated_at", -1)])
    return collection


def _storage_label() -> str:
    return "mongodb"

def _serialize_document(document: dict[str, Any]) -> dict[str, Any]:
    serialized = dict(document)
    serialized["_id"] = str(serialized.get("_id") or "")
    tests = serialized.get("tests")
    if isinstance(tests, dict):
        serialized["tests"] = {
            key: _serialize_test_entry(value)
            for key, value in tests.items()
        }
    return serialized


def _serialize_test_entry(value: Any) -> Any:
    if not isinstance(value, dict):
        return value
    entry = dict(value)
    fields = _test_commit_fields(
        entry.get("test_version"),
        stored_ref=_text(entry.get("test_commit_hash")),
        stored_id=_text(entry.get("test_commit_id")),
    )
    entry.update(fields)
    return entry


def _test_key(test_name: str) -> str:
    number_match = re.match(r"^\s*(\d+)\.", test_name)
    if number_match:
        return f"test{number_match.group(1)}"
    normalized = re.sub(r"[^a-z0-9]+", "_", test_name.casefold()).strip("_")
    return f"test_{normalized or 'default'}"


def list_products() -> dict[str, Any]:
    return {
        "products": [
            {
                "key": product["key"],
                "label": product["label"],
                "test_names": list(product["test_names"]),
            }
            for product in PRODUCTS
        ]
    }


def get_current_robot_versions(
    ip: str, port: int = setting.ROBOT_HEALTH_PORT, *, use_ssh: bool = False,
) -> dict[str, Any]:
    captured = _collect_versions(ip, port, "robot", require_barcode=False, use_ssh=use_ssh)
    return {
        "ip": ip,
        "port": port,
        "queried_at": _utc_now(),
        **captured,
    }


def _duro_tests(product_id: str, parent_id: str) -> dict[str, str]:
    catalog = apply_catalog_settings(duro_service.get_version_catalog())
    for group in catalog.groups:
        if group.product_id == product_id and group.parent_id == parent_id:
            return {
                child.id: child.name.strip() or child.cpn or child.id
                for child in group.children if child.comparison_enabled
            }
    raise ValueError("未找到对应的 Duro 产品和版本组")


def _rule_test_name(component_id: str, tests: dict[str, str]) -> str:
    if component_id.startswith(MANUAL_TEST_PREFIX):
        name = component_id.removeprefix(MANUAL_TEST_PREFIX)
        if not name or name != name.strip() or len(name) > 200 or not name.isprintable():
            raise ValueError("请填写有效的手动测试字段，最多 200 个字符")
        return name
    if component_id not in tests:
        raise ValueError("Duro 测试子项不存在或已取消勾选")
    return tests[component_id]


def capture_version(
    *,
    ip: str,
    port: int,
    product_type: str,
    test_name: str,
    queried_by: str = "",
    use_ssh: bool = False,
    duro_product_id: str | None = None,
    duro_parent_id: str | None = None,
    duro_component_id: str | None = None,
) -> dict[str, Any]:
    normalized_product_type = str(product_type or "").strip()
    product = _PRODUCT_BY_KEY.get(normalized_product_type)
    if product is None:
        raise ValueError("不支持的产品类型")
    normalized_test_name = str(test_name or "").strip()
    if duro_component_id:
        if not duro_product_id or not duro_parent_id:
            raise ValueError("请选择 Duro 产品和版本组")
        rule = _get_rule_collection().find_one({
            "product_type": normalized_product_type,
            "duro_product_id": duro_product_id,
            "duro_parent_id": duro_parent_id,
            "duro_component_ids": duro_component_id,
        })
        if not rule:
            raise ValueError("该测试项未在当前产品的对比规则中配置，请刷新规则")
        tests = {} if duro_component_id.startswith(MANUAL_TEST_PREFIX) else _duro_tests(duro_product_id, duro_parent_id)
        normalized_test_name = _rule_test_name(duro_component_id, tests)
    elif normalized_test_name not in product["test_names"]:
        raise ValueError("测试过程不属于所选产品")

    queried_at = _utc_now()
    captured = _collect_versions(ip, port, normalized_product_type, require_barcode=False, use_ssh=use_ssh)
    manual_robot_sn = normalized_product_type == "robot" and bool(
        re.search(r"\bZ STAGE SUBASSEMBLY TEST(?: TOUCHPOINT)?$", normalized_test_name, re.IGNORECASE)
    )
    barcode = None if manual_robot_sn else normalize_serial(captured.get("barcode"))
    commit_fields = _test_commit_fields(captured.get("test_version"))
    test_entry = {
        "test_name": normalized_test_name,
        "queried_by": str(queried_by or "").strip(),
        "sn": barcode,
        "robot_ip": ip,
        **commit_fields,
        "queried_at": queried_at,
        **({"robot": captured["robot"]} if "robot" in captured else {}),
        **({"subsystems": captured["subsystems"]} if "subsystems" in captured else {}),
        **({"instrument": captured["instrument"]} if "instrument" in captured else {}),
    }
    if duro_product_id and duro_parent_id:
        test_entry.update(duro_product_id=duro_product_id, duro_parent_id=duro_parent_id)
    if duro_component_id:
        test_entry["duro_component_id"] = duro_component_id
    if not barcode or barcode in {"-", "—"}:
        capture_id = uuid4().hex
        with _PERSIST_LOCK:
            now = monotonic()
            for key in list(_PENDING_CAPTURES):
                if _PENDING_CAPTURES[key][0] <= now:
                    del _PENDING_CAPTURES[key]
            if len(_PENDING_CAPTURES) >= 256:
                del _PENDING_CAPTURES[next(iter(_PENDING_CAPTURES))]
            _PENDING_CAPTURES[capture_id] = (now + _CAPTURE_TTL_SECONDS, normalized_product_type, test_entry)
        return {
            "requires_barcode": True,
            "capture_id": capture_id,
            "barcode_reason": "z_stage" if manual_robot_sn else "missing",
        }
    return _save_capture(normalized_product_type, test_entry)


def complete_barcode_capture(capture_id: str, barcode: str) -> dict[str, Any]:
    serial = normalize_serial(barcode)
    if not serial or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}", serial):
        raise ValueError("请输入有效的产品条码")
    with _PERSIST_LOCK:
        pending = _PENDING_CAPTURES.get(capture_id)
        if not pending or pending[0] <= monotonic():
            _PENDING_CAPTURES.pop(capture_id, None)
            raise LookupError("补录已过期或已完成，请重新查询")
        _, product_type, entry = pending
        result = _save_capture(product_type, {**entry, "sn": serial, "barcode_source": "manual"})
        del _PENDING_CAPTURES[capture_id]
        return result


def _save_capture(normalized_product_type: str, test_entry: dict[str, Any]) -> dict[str, Any]:
    product = _PRODUCT_BY_KEY[normalized_product_type]
    barcode = test_entry["sn"]
    if test_entry.get("duro_component_id"):
        scope = [test_entry[key] for key in ("duro_product_id", "duro_parent_id", "duro_component_id")]
        test_key = "duro_" + sha256("\x00".join(scope).encode()).hexdigest()
    else:
        test_key = _test_key(test_entry["test_name"])
    collection = _get_collection()

    with _PERSIST_LOCK:
        lookup = {"barcode": barcode}
        existing = collection.find_one(lookup)
        if existing and existing.get("product_type") not in (None, normalized_product_type):
            raise ValueError("该条码已用于其他产品类型")
        tests = dict(existing.get("tests") or {}) if existing else {}
        previous = tests.get(test_key)
        tests[test_key] = test_entry
        now = _utc_now()
        collection.update_one(
            lookup,
            {
                "$set": {
                    "barcode": barcode,
                    "sn": barcode,
                    "product_type": normalized_product_type,
                    "product_name": product["label"],
                    "robot_ip": test_entry["robot_ip"],
                    "tests": tests,
                    "queried_by": test_entry["queried_by"],
                    "updated_at": now,
                },
                "$setOnInsert": {"created_at": now},
            },
            upsert=True,
        )
        stored = collection.find_one(lookup) or {}

    return {
        "success": True,
        "created": existing is None,
        "storage": _storage_label(),
        "test_key": test_key,
        "previous_test": _serialize_test_entry(previous) if previous and not previous.get("comparison_status") else None,
        "test": test_entry,
        "record": _serialize_document(stored),
    }


def record_comparison(record_id: str, test_key: str, queried_at: str, status: str, previous_failed: bool) -> int:
    if not re.fullmatch(r"(?:test\w*|duro_[a-f0-9]{64})", test_key) or not queried_at:
        raise ValueError("无效的测试记录")
    collection = _get_collection()
    ids = [record_id, ObjectId(record_id)] if ObjectId.is_valid(record_id) else [record_id]
    entry = f"tests.{test_key}"
    selector = {"_id": {"$in": ids}, f"{entry}.queried_at": queried_at}
    with _PERSIST_LOCK:
        result = collection.find_one_and_update(
            {**selector, f"{entry}.comparison_status": {"$exists": False}},
            {
                "$set": {f"{entry}.comparison_status": status},
                "$inc": {"alert_count": int(status == "FAIL") + int(previous_failed)},
            },
            projection={"alert_count": 1},
            return_document=True,
        )
        if result is None:
            result = collection.find_one({**selector, f"{entry}.comparison_status": status}, {"alert_count": 1})
    if result is None:
        raise LookupError("版本记录已更新，请刷新")
    return result["alert_count"]


def list_history(*, page: int = 1, page_size: int = 100) -> dict[str, Any]:
    normalized_page = max(1, int(page))
    normalized_page_size = max(1, min(500, int(page_size)))
    collection = _get_collection()
    total = collection.count_documents({})
    documents = list(
        collection.find({})
        .sort([("updated_at", -1), ("barcode", 1)])
        .skip((normalized_page - 1) * normalized_page_size)
        .limit(normalized_page_size)
    )
    return {
        "records": [_serialize_document(document) for document in documents],
        "total": total,
        "page": normalized_page,
        "page_size": normalized_page_size,
        "storage": _storage_label(),
    }


def delete_history_record(record_id: str) -> dict[str, Any]:
    normalized_id = str(record_id or "").strip()
    if not normalized_id:
        raise ValueError("版本记录 ID 不能为空")
    collection = _get_collection()
    result = collection.delete_one({"_id": normalized_id})
    if not result.deleted_count and ObjectId.is_valid(normalized_id):
        result = collection.delete_one({"_id": ObjectId(normalized_id)})
    return {"success": bool(getattr(result, "deleted_count", 0)), "id": normalized_id}


def _normalize_rule_payload(payload: dict[str, Any]) -> dict[str, Any]:
    product_type = str(payload.get("product_type") or "").strip()
    if product_type not in _PRODUCT_BY_KEY:
        raise ValueError("不支持的产品类型")
    fields = [str(field).strip() for field in payload.get("fields") or []]
    allowed_fields = {"test_version", "app_version", "firmware"}
    normalized_fields = [field for field in fields if field in allowed_fields]
    if not normalized_fields:
        raise ValueError("至少需要一个对比字段")
    test_names = [str(item).strip() for item in payload.get("test_names") or [] if str(item).strip()]
    if not test_names:
        raise ValueError("至少需要一个对比测试")
    component_ids = payload.get("duro_component_ids") or []
    if component_ids:
        tests = _duro_tests(_text(payload.get("duro_product_id")), _text(payload.get("duro_parent_id")))
        if len(set(component_ids)) != len(component_ids):
            raise ValueError("测试字段不能重复")
        test_names = [_rule_test_name(item, tests) for item in component_ids]
    return {
        "product_type": product_type,
        "product_name": _text(payload.get("product_name"), str(_PRODUCT_BY_KEY[product_type]["label"])),
        "duro_product_id": _text(payload.get("duro_product_id")),
        "duro_product_label": _text(payload.get("duro_product_label")),
        "duro_parent_id": _text(payload.get("duro_parent_id")),
        "duro_parent_label": _text(payload.get("duro_parent_label")),
        "test_names": test_names,
        "duro_component_ids": component_ids,
        "fields": normalized_fields,
    }


def list_comparison_rules() -> dict[str, Any]:
    collection = _get_rule_collection()
    records = list(collection.find({}).sort([("updated_at", -1), ("product_name", 1)]))
    return {
        "rules": [_serialize_document(record) for record in records],
        "total": len(records),
        "storage": "mongodb",
    }


def create_comparison_rule(payload: dict[str, Any]) -> dict[str, Any]:
    collection = _get_rule_collection()
    now = _utc_now()
    document = {
        "_id": uuid4().hex,
        **_normalize_rule_payload(payload),
        "created_at": now,
        "updated_at": now,
    }
    collection.insert_one(document)
    return _serialize_document(document)


def update_comparison_rule(rule_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    collection = _get_rule_collection()
    update = {
        **_normalize_rule_payload(payload),
        "updated_at": _utc_now(),
    }
    result = collection.update_one({"_id": str(rule_id)}, {"$set": update})
    if getattr(result, "matched_count", 0) == 0:
        raise KeyError(rule_id)
    document = collection.find_one({"_id": str(rule_id)}) or {"_id": str(rule_id), **update}
    return _serialize_document(document)


def delete_comparison_rule(rule_id: str) -> dict[str, Any]:
    collection = _get_rule_collection()
    result = collection.delete_one({"_id": str(rule_id)})
    return {"success": bool(getattr(result, "deleted_count", 0)), "id": str(rule_id)}
