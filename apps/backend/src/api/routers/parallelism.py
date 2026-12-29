import asyncio
import hmac
import json
import logging
import os
import re
import secrets
import socket
import sqlite3
import time
from datetime import datetime, timezone
from ipaddress import IPv4Address, IPv4Network
from typing import Literal
from urllib.parse import quote

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, ConfigDict, Field

from modules import parallelism_history as history
from modules import parallelism_registry as registry
from modules.auth.dependencies import get_auth_service, require_platform_access
from modules.auth.permissions import role_has_module


def require_testing(user=Depends(require_platform_access), service=Depends(get_auth_service)):
    if not role_has_module(service.store.get_role_permissions(), user.role, "product_line_tests"):
        raise HTTPException(403, "Production testing permission required")


router = APIRouter(prefix="/parallelism", dependencies=[Depends(require_testing)])
logger = logging.getLogger(__name__)
TestName = Literal["z_leveling_test", "ch8_leveling_test", "ch96_leveling_test", "gripper_leveling_test"]


class RunRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    test: TestName
    robot_ip: IPv4Address
    robot_sn: str = Field(min_length=1, max_length=64)
    operator_name: str = Field(min_length=1, max_length=80)
    max_attempts: int = Field(default=3, ge=1, le=3, strict=True)
    device_id: str = Field(min_length=1, max_length=100)
    config_code: str | None = Field(default=None, pattern=r"^PI-[A-F0-9]{16}$")
    simulated: bool = Field(strict=True)


def configuration():
    try:
        network = IPv4Network(os.getenv("PARALLELISM_NETWORK", "192.168.6.0/24"))
        keys = json.loads(os.getenv("PARALLELISM_CONTROLLERS", "{}"))
        if not network.is_private or network.prefixlen < 24 or not isinstance(keys, dict):
            raise ValueError
        for address, key in keys.items():
            if not host(IPv4Address(address), network) or not isinstance(key, str) or not re.fullmatch(r"[!-~]{16,256}", key):
                raise ValueError
        return network, keys
    except (TypeError, ValueError) as exc:
        raise HTTPException(503, "Invalid parallelism controller configuration") from exc


def host(address, network):
    return address in network and address not in (network.broadcast_address, network.network_address)


def discover(network):
    addresses = set()
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        sock.sendto(b"PARALLELISM_DISCOVERY_V1", (str(network.broadcast_address), 4210))
        deadline = time.monotonic() + 1
        while (remaining := deadline - time.monotonic()) > 0:
            sock.settimeout(remaining)
            try:
                data, (address, port) = sock.recvfrom(4096)
                if port != 4210 or not host(IPv4Address(address), network):
                    continue
                payload = json.loads(data)
            except socket.timeout:
                break
            except (ValueError, RecursionError):
                continue
            if (isinstance(payload, dict) and payload.get("protocol") == "parallelism-discovery-v1"
                    and payload.get("ip", address) == address and payload.get("device_id")):
                addresses.add(address)
    return addresses


async def identify(client, address, keys, registered):
    challenge = secrets.token_hex(16)
    try:
        response = await client.get(f"http://{address}:8080/health", timeout=2,
                                    headers={"X-Controller-Challenge": challenge})
        response.raise_for_status()
        data = response.json()
        if (not isinstance(data, dict) or data.get("service") != "parallelism-automation"
                or data.get("ok") is not True or not isinstance(data.get("device_id"), str)
                or not data["device_id"].strip() or len(data["device_id"]) > 100
                or not isinstance(data.get("capabilities"), list)):
            return None
        key = keys.get(address)
        code = data.get("config_code")
        nonce = None
        if code is not None:
            if not isinstance(code, str) or not re.fullmatch(r"PI-[A-F0-9]{16}", code):
                return None
            key = registered.get(code, key)
            if key and registry.config_code(key) != code:
                key = None
        if code and key:
            nonce = data.get("nonce")
            if (not isinstance(nonce, str) or not re.fullmatch(r"[0-9a-f]{32}", nonce)
                    or not isinstance(data.get("simulated"), bool)):
                return None
            message = f"parallelism-v1:{challenge}:{data['device_id']}:{int(data['simulated'])}:{nonce}"
            expected = hmac.digest(key.encode(), message.encode(), "sha256").hex()
            proof = data.get("proof")
            if not isinstance(proof, str) or not hmac.compare_digest(expected.encode(), proof.encode()):
                return None
        return {
            "ip": address, "device_id": data["device_id"].strip(), "model": data.get("model", ""),
            "config_code": code, "configured": bool(key), "can_rename": True,
            "firmware": data.get("firmware", ""), "simulated": bool(data.get("simulated")),
            "capabilities": data["capabilities"], "job_status": data.get("job_status", "idle"),
            "job_id": data.get("job_id"),
        }, key, nonce
    except (httpx.HTTPError, ValueError):
        return None


@router.get("/devices")
async def devices():
    network, keys = configuration()
    registered = registry.registered()
    try:
        addresses = await asyncio.to_thread(discover, network)
    except OSError as exc:
        if not keys:
            raise HTTPException(503, "Controller discovery unavailable") from exc
        addresses = set()
    async with httpx.AsyncClient(trust_env=False) as client:
        results = await asyncio.gather(*(identify(client, ip, keys, registered)
                                         for ip in sorted(addresses | keys.keys(), key=IPv4Address)))
    unique = {}
    for result in results:
        if not result:
            continue
        device = result[0]
        identity = device["device_id"].casefold()
        previous = unique.get(identity)
        if not previous or (device["configured"] and not previous["configured"]):
            unique[identity] = device
    for device in unique.values():
        device["alias"] = registry.alias_for(device["device_id"], device["config_code"] if device["configured"] else None)
    return list(unique.values())


class AliasRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    alias: str = Field(max_length=40, pattern=r"^[^\x00-\x1f\x7f]*$")


class DeviceAliasRequest(AliasRequest):
    device_id: str = Field(min_length=1, max_length=100)


@router.put("/devices/alias")
async def rename_device(request: DeviceAliasRequest):
    online = await devices()
    device = next((item for item in online if item["device_id"].casefold() == request.device_id.casefold()), None)
    if not device:
        raise HTTPException(404, "Controller offline, refresh devices")
    code = device["config_code"] if device["configured"] else None
    try:
        registry.rename_device(device["device_id"], request.alias, code)
    except sqlite3.IntegrityError as exc:
        raise HTTPException(409, "Controller alias already in use") from exc
    return {"device_id": device["device_id"], "alias": request.alias or None}


@router.put("/devices/{code}/alias")
def rename(code: str, request: AliasRequest):
    try:
        if not registry.rename(code, request.alias):
            raise HTTPException(404, "Controller not registered")
    except sqlite3.IntegrityError as exc:
        raise HTTPException(409, "Controller alias already in use") from exc
    return {"alias": request.alias or None}


@router.get("/history")
def records(page: int = Query(1, ge=1), size: int = Query(20, ge=1, le=100), running: bool = False):
    return history.page(page, size, running)


@router.get("/history/{record_id}")
def record_detail(record_id: str):
    return history.detail(record_id)


@router.get("/history/{record_id}/csv")
def download_csv(record_id: str, original: bool = False):
    record = history.get(record_id)
    content = record["report_csv"] if original else history.summary(record)[0]
    if not content:
        raise HTTPException(409, "No report available")
    filename = quote(history.filename(record))
    return Response(content, media_type="text/csv", headers={
        "Content-Disposition": f"attachment; filename*=UTF-8''{filename}",
    })


@router.post("/history/{record_id}/drive")
def upload_csv(record_id: str):
    return history.upload(record_id)


async def forward(address: IPv4Address, path: str, method: str, run: RunRequest | None = None,
                  expected_device: str | None = None):
    network, keys = configuration()
    if not host(address, network):
        raise HTTPException(403, "Controller not configured")
    async with httpx.AsyncClient(trust_env=False, timeout=5, follow_redirects=False) as client:
        registered = registry.registered()
        if str(address) not in keys and not registered:
            raise HTTPException(403, "Controller not configured")
        identified = await identify(client, str(address), keys, registered)
        if not identified:
            raise HTTPException(503, "Controller offline or identity check failed")
        device, key, nonce = identified
        if expected_device and expected_device != device["device_id"]:
            raise HTTPException(409, "Controller changed")
        if not key:
            raise HTTPException(403, "Controller not configured")
        if run:
            device["alias"] = registry.alias_for(device["device_id"], device["config_code"])
            if not host(run.robot_ip, network) or run.robot_ip == address or str(run.robot_ip) in keys:
                raise HTTPException(422, "Invalid OT3 address")
            if (device["device_id"] != run.device_id or device["simulated"] != run.simulated
                    or device["config_code"] != run.config_code
                    or run.test not in device["capabilities"]):
                raise HTTPException(409, "Controller changed, refresh devices")
            if device["job_status"] in ("running", "queued", "waiting_adjustment", "paused", "cancelling"):
                raise HTTPException(409, "Controller busy")
            await asyncio.to_thread(history.collection)
        try:
            request = client.build_request(
                method, f"http://{address}:8080/api/v1/leveling/{path}",
                json=run.model_dump(mode="json", exclude={"device_id", "simulated", "config_code"}) if run else None,
            )
            if nonce:
                prefix = f"command-v1:{nonce}:{method}:{request.url.path}:".encode()
                request.headers["X-Controller-Nonce"] = nonce
                request.headers["X-Controller-Signature"] = hmac.digest(key.encode(), prefix + request.content, "sha256").hex()
            else:
                request.headers["X-Device-Key"] = key
            response = await client.send(request)
            payload = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise HTTPException(502, "Controller response unavailable") from exc
        if response.status_code not in (200, 202):
            code = response.status_code if response.status_code in (403, 404, 409, 422) else 502
            raise HTTPException(code, "Controller rejected request")
        if (not isinstance(payload, dict) or not isinstance(payload.get("job_id"), str)
                or not re.fullmatch(r"[A-Za-z0-9-]{1,64}", payload["job_id"])
                or payload.get("status") not in ("queued", "running", "waiting_adjustment", "paused", "cancelling",
                                                 "cancelled", "succeeded", "failed")
                or (not run and payload["job_id"] != path.split("/")[1])):
            raise HTTPException(502, "Invalid controller response")
        if run:
            await asyncio.to_thread(history.start, device, run, payload)
        else:
            await asyncio.to_thread(history.update, device["device_id"], payload)
        payload.pop("report_csv", None)
        return payload


async def refresh_record(record):
    try:
        await forward(IPv4Address(record["ip"]), f"jobs/{record['job_id']}", "GET",
                      expected_device=record["device_id"])
    except HTTPException as exc:
        elapsed = datetime.now(timezone.utc) - datetime.fromisoformat(record["started_at"])
        if exc.status_code == 404 or elapsed.total_seconds() > 3600:
            await asyncio.to_thread(history.interrupted, record["id"])


async def monitor_history():
    while True:
        try:
            pending = await asyncio.to_thread(history.pending)
            await asyncio.gather(*(refresh_record(record) for record in pending))
        except Exception:
            logger.exception("Unable to refresh parallelism history")
        await asyncio.sleep(3)


@router.post("/{address}/jobs", status_code=202)
async def start(address: IPv4Address, run: RunRequest):
    return await forward(address, "run", "POST", run)


@router.get("/{address}/jobs/{job_id}")
async def status(address: IPv4Address, job_id: str):
    if not re.fullmatch(r"[A-Za-z0-9-]{1,64}", job_id):
        raise HTTPException(422, "Invalid job ID")
    return await forward(address, f"jobs/{job_id}", "GET")


@router.post("/{address}/jobs/{job_id}/{action}")
async def control(address: IPv4Address, job_id: str,
                  action: Literal["cancel", "confirm", "pause", "resume"]):
    if not re.fullmatch(r"[A-Za-z0-9-]{1,64}", job_id):
        raise HTTPException(422, "Invalid job ID")
    return await forward(address, f"jobs/{job_id}/{action}", "POST")
