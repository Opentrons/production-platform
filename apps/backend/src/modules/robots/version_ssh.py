from __future__ import annotations

import json
import re
from typing import Any

from modules.robots.files.ssh_client import OpentronsSshClient, OpentronsSshError
from modules.robots.identity import normalize_serial


_PROBE = """cd /opt/opentrons-robot-server || exit 1
timeout 35 python3 -B - MODE <<'PY'
import asyncio
import json
import sys
from pathlib import Path

from opentrons_hardware.drivers.can_bus.driver import CanDriver
from opentrons_hardware.drivers.can_bus.can_messenger import CanMessenger
from opentrons_hardware.hardware_control.network import CanNetworkInfo


def read_text(path):
    try:
        return Path(path).read_text(errors="replace").strip()
    except OSError:
        return ""


async def probe():
    metadata = json.loads(read_text("/etc/VERSION.json"))
    result = {
        "api_version": metadata.get("opentrons_api_version"),
        "system_version": metadata.get("openembedded_version"),
        "test_version": read_text("/data/.hardware-testing-description"),
        "barcode": read_text("/var/serial"),
        "tools": [],
    }
    driver = await CanDriver.build(interface="socketcan", channel="can0")
    try:
        async with CanMessenger(driver) as messenger:
            devices = await CanNetworkInfo(messenger).probe(timeout=1.0)
            result["nodes"] = {
                node.name: {"current_fw_version": info.version, "ok": info.ok}
                for node, info in devices.items()
            }
            if sys.argv[1] == "instrument":
                from opentrons_hardware.hardware_control.tools.detector import OneshotToolDetector
                tools = await asyncio.wait_for(OneshotToolDetector(messenger).detect(), timeout=4)
                for mount in ("left", "right", "gripper"):
                    tool = getattr(tools, mount, None)
                    if tool:
                        result["tools"].append({
                            "mount": mount,
                            "name": "gripper" if mount == "gripper" else tool.name.name,
                            "model": tool.model,
                            "serial": tool.serial,
                        })
    finally:
        driver.shutdown()
    print(json.dumps(result))


asyncio.run(probe())
PY"""


def read_version_snapshot(ip: str, *, instrument: bool) -> dict[str, Any]:
    command = _PROBE.replace("MODE", "instrument" if instrument else "robot")
    try:
        status, output, stderr = OpentronsSshClient(ip).exec_command(command, timeout=40)
    except OpentronsSshError as exc:
        raise RuntimeError(f"SSH 连接 {ip} 失败: {exc}") from exc
    if status:
        reason = stderr.strip().splitlines()[-1][:200] if stderr.strip() else f"exit {status}"
        raise RuntimeError(f"SSH 读取 Flex 版本失败: {reason}")
    try:
        snapshot = json.loads(output)
    except ValueError as exc:
        raise RuntimeError("SSH 未返回有效的版本数据") from exc
    if not isinstance(snapshot, dict) or not isinstance(snapshot.get("nodes"), dict):
        raise RuntimeError("SSH 未返回 CAN 节点信息")
    if not snapshot.get("api_version") or not snapshot.get("test_version"):
        raise RuntimeError("SSH 未读到 API Version 或 Test Version，请检查设备版本文件")
    return snapshot


_SERIAL_PREFIXES = {
    "p1000_single": "P1KS",
    "p1000_multi": "P1KM",
    "p1000_multi_em": "P1KP",
    "p50_single": "P50S",
    "p50_multi": "P50M",
    "p1000_96": "P1KH",
    "p50_96": "P50H",
    "p200_96": "P2HH",
    "gripper": "GRP",
}


def _instrument_barcode(name: str, model: str, serial: Any) -> str | None:
    prefix = _SERIAL_PREFIXES.get(name)
    suffix = normalize_serial(serial)
    version = re.fullmatch(r"(\d+)\.(\d+)", model)
    if not prefix or not version or not suffix or not re.fullmatch(r"[a-zA-Z0-9]+", suffix):
        return None
    return f"{prefix}V{version[1]}{version[2]}{suffix}"


def snapshot_instruments(snapshot: dict[str, Any]) -> list[dict[str, Any]]:
    instruments = []
    for tool in snapshot["tools"]:
        name = tool["name"]
        model = str(tool["model"] or "")
        mount = tool["mount"]
        gripper = mount == "gripper"
        subsystem = "gripper" if gripper else f"pipette_{mount}"
        node = snapshot["nodes"].get(subsystem, {})
        instruments.append({
            "instrumentType": "gripper" if gripper else "pipette",
            "instrumentName": name,
            "instrumentModel": f"gripperV{model}" if gripper else f"{name}_v{model}",
            "channels": 96 if name.endswith("_96") else 8 if "_multi" in name else None,
            "serialNumber": _instrument_barcode(name, model, tool.get("serial")),
            "mount": "extension" if gripper else mount,
            "subsystem": subsystem,
            "firmwareVersion": node.get("current_fw_version"),
            "ok": node.get("ok"),
        })
    return instruments
