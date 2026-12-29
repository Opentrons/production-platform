import asyncio
import hashlib
import hmac
import json
import os
import re
import secrets
import threading
import time
import uuid
from contextlib import asynccontextmanager
from copy import deepcopy
from ipaddress import IPv4Address, IPv4Network
from pathlib import Path
from typing import Literal

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from .leveling import run_test


PROFILES = {"z_leveling_test": 13, "ch8_leveling_test": 4, "ch96_leveling_test": 10, "gripper_leveling_test": 3}
ACTIVE = {"queued", "running", "waiting_adjustment", "paused", "cancelling"}


class Start(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    test: Literal["z_leveling_test", "ch8_leveling_test", "ch96_leveling_test", "gripper_leveling_test"]
    robot_ip: IPv4Address
    robot_sn: str = Field(min_length=1, max_length=64)
    operator_name: str = Field(default="", max_length=80)
    max_attempts: int = Field(default=3, ge=1, le=3, strict=True)


class Job:
    def __init__(self, request: Start, simulate: bool):
        self.request = request
        self.cancelled = threading.Event()
        self.pause_requested = threading.Event()
        self.resume_event = threading.Event()
        self.confirmed = False
        self.pause_logged = False
        self.lock = threading.RLock()
        self.deadline = time.monotonic() + 1800
        self.result = dict(request.model_dump(mode="json"), simulated=simulate, measurements=[], logs=[])
        self.report_csv = None
        self.data = {
            "job_id": uuid.uuid4().hex, "status": "queued", "result": self.result,
            "point_index": 0, "total_points": PROFILES[request.test], "attempt": 0, "error": "",
        }

    def snapshot(self):
        with self.lock:
            return deepcopy(self.data)

    def log(self, message):
        with self.lock:
            logs = self.result["logs"]
            logs.append(f"{time.strftime('%H:%M:%S')}  {message}")
            del logs[:-250]

    def check(self):
        if self.cancelled.is_set():
            raise RuntimeError("Cancelled")
        if time.monotonic() >= self.deadline:
            raise TimeoutError("Test timed out")
        if self.pause_requested.is_set():
            with self.lock:
                self.data["status"] = "paused"
                if not self.pause_logged:
                    self.log("Test paused at a safe checkpoint")
                    self.pause_logged = True
            while self.pause_requested.is_set():
                if self.cancelled.is_set():
                    raise RuntimeError("Cancelled")
                if time.monotonic() >= self.deadline:
                    raise TimeoutError("Test timed out")
                self.resume_event.wait(0.2)
            with self.lock:
                self.data["status"] = "running"
                self.pause_logged = False
                self.log("Test resumed")

    def progress(self, slot, attempt):
        self.check()
        with self.lock:
            self.data.update(point_index=len(self.result["measurements"]), attempt=attempt)
            self.log(f"{slot.mount.value} / {slot.slot_name.name} · attempt {attempt}")

    def adjust(self, difference):
        self.check()
        with self.lock:
            self.result["adjustment_diff_mm"] = round(difference, 3)
            if self.confirmed and difference <= 0.03:
                self.data["status"] = "running"
                return True
            self.confirmed = False
            self.data["status"] = "waiting_adjustment"
            return False

    def measure(self, slot, attempt, difference, spec, values):
        with self.lock:
            passed = difference <= spec
            difference = round(difference, 3)
            spec = round(spec, 3)
            values = {key: round(value, 3) for key, value in values.items()}
            self.log(f"{slot.slot_name.name} · Δ {difference:.3f} / {spec:.3f} mm")
            if passed or attempt >= self.request.max_attempts:
                self.result["measurements"].append({
                    "point": slot.slot_name.name, "mount": slot.mount.value, "attempts": attempt,
                    "direction": self.direction, "difference": difference, "tolerance": spec,
                    "pass": passed, "channels": list(values), "adjusted_values": list(values.values()),
                })

    def execute(self, ports):
        try:
            self.check()
            with self.lock:
                self.data["status"] = "running"
                self.log("Simulation" if self.result["simulated"] else "Checking USB fixtures")
            status = asyncio.run(run_test(
                self.request.test.removesuffix("_leveling_test"), str(self.request.robot_ip),
                self.request.robot_sn, self.request.operator_name, ports, Path.cwd(),
                self.result["simulated"], job=self,
            ))
            self.check()
            with self.lock:
                points = self.result["measurements"]
                if len(points) != self.data["total_points"]:
                    raise RuntimeError("Incomplete measurements")
                self.result["passed"] = status == "PASS" and all(item["pass"] for item in points)
                self.data["status"] = "succeeded"
                self.data["report_csv"] = self.report_csv
                self.log(status)
        except Exception as exc:
            with self.lock:
                complete = len(self.result["measurements"]) == self.data["total_points"]
                if complete and not self.cancelled.is_set():
                    self.data.update(status="succeeded", error="")
                    self.result["passed"] = False
                    self.data["report_csv"] = self.report_csv
                    self.log(f"FAIL · {exc}")
                else:
                    self.data.update(status="cancelled" if self.cancelled.is_set() else "failed", error=str(exc)[:500])
                    self.result["passed"] = False
                    self.log(self.data["error"])


def create_app(simulate=False, ports=None):
    key = os.getenv("PARALLELISM_API_KEY", "")
    if not re.fullmatch(r"[!-~]{16,256}", key) or key == "replace-with-a-private-device-key":
        raise ValueError("Set PARALLELISM_API_KEY to a private ASCII device key (16+ characters)")
    network = IPv4Network(os.getenv("PARALLELISM_NETWORK", "192.168.6.0/24"))
    if not network.is_private or network.prefixlen < 24:
        raise ValueError("Use a private controller subnet of /24 or smaller")
    info = {
        "device_id": f"pi-{uuid.getnode():012x}", "model": "Raspberry Pi", "firmware": "1.1.0",
        "config_code": "PI-" + hashlib.sha256(key.encode()).hexdigest()[:16].upper(),
        "capabilities": ["leveling", *PROFILES], "simulated": simulate,
    }
    current = None
    completed = {}
    guard = threading.Lock()
    pending = {}

    class Discovery(asyncio.DatagramProtocol):
        def connection_made(self, transport):
            self.transport = transport

        def datagram_received(self, data, addr):
            if data == b"PARALLELISM_DISCOVERY_V1" and IPv4Address(addr[0]) in network:
                reply = dict(info, protocol="parallelism-discovery-v1")
                self.transport.sendto(json.dumps(reply).encode(), addr)

    @asynccontextmanager
    async def lifespan(app):
        transport, _ = await asyncio.get_running_loop().create_datagram_endpoint(
            Discovery, local_addr=("0.0.0.0", 4210),
        )
        try:
            yield
        finally:
            transport.close()
            if current:
                current.cancelled.set()

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)

    async def authorize(request: Request, x_device_key: str = Header(default=""),
                        x_controller_nonce: str = Header(default=""), x_controller_signature: str = Header(default="")):
        if secrets.compare_digest(x_device_key.encode(), key.encode()):
            return
        with guard:
            expires = pending.pop(x_controller_nonce, 0)
        if expires <= time.monotonic():
            raise HTTPException(403, "Device key required")
        prefix = f"command-v1:{x_controller_nonce}:{request.method}:{request.url.path}:".encode()
        expected = hmac.digest(key.encode(), prefix + await request.body(), "sha256").hex()
        if not secrets.compare_digest(expected.encode(), x_controller_signature.encode()):
            raise HTTPException(403, "Device key required")

    @app.get("/health")
    @app.get("/api/v1/device")
    def health(x_controller_challenge: str = Header(default="", pattern="^([0-9a-f]{32})?$")):
        with guard:
            state = current.snapshot() if current else {}
        result = dict(info, ok=True, service="parallelism-automation",
                      job_status=state.get("status", "idle"), job_id=state.get("job_id"))
        if x_controller_challenge:
            nonce = secrets.token_hex(16)
            with guard:
                if len(pending) >= 128:
                    pending.pop(next(iter(pending)))
                pending[nonce] = time.monotonic() + 10
            result["nonce"] = nonce
            message = f"parallelism-v1:{x_controller_challenge}:{info['device_id']}:{int(simulate)}:{nonce}"
            result["proof"] = hmac.digest(key.encode(), message.encode(), "sha256").hex()
        return result

    @app.get("/api/v1/leveling/profiles")
    def profiles():
        return {"tests": [{"test": name, "points": count, "manual_adjustment": name == "z_leveling_test"}
                          for name, count in PROFILES.items()]}

    @app.post("/api/v1/leveling/run", status_code=202, dependencies=[Depends(authorize)])
    def start(request: Start):
        nonlocal current
        if request.robot_ip not in network or request.robot_ip in (network.network_address, network.broadcast_address):
            raise HTTPException(422, "Invalid OT3 network")
        with guard:
            if current and current.snapshot()["status"] in ACTIVE:
                raise HTTPException(409, "Controller busy")
            if current:
                completed[current.data["job_id"]] = current.snapshot()
                if len(completed) > 8:
                    completed.pop(next(iter(completed)))
            current = Job(request, simulate)
            initial = current.snapshot()
            threading.Thread(target=current.execute, args=(ports or [],), daemon=False).start()
            return initial

    def find(job_id: str, _=Depends(authorize)):
        with guard:
            if not current or current.data["job_id"] != job_id:
                raise HTTPException(404, "Job not found")
            return current

    @app.get("/api/v1/leveling/jobs/{job_id}", dependencies=[Depends(authorize)])
    def get_job(job_id: str):
        with guard:
            if current and current.data["job_id"] == job_id:
                return current.snapshot()
            if job_id in completed:
                return completed[job_id]
            raise HTTPException(404, "Job not found")

    @app.post("/api/v1/leveling/jobs/{job_id}/cancel")
    def cancel(job: Job = Depends(find)):
        with job.lock:
            if job.data["status"] not in ACTIVE:
                raise HTTPException(409, "Job finished")
            job.cancelled.set()
            job.resume_event.set()
            job.data["status"] = "cancelling"
            return job.snapshot()

    @app.post("/api/v1/leveling/jobs/{job_id}/pause", dependencies=[Depends(authorize)])
    def pause(job: Job = Depends(find)):
        with job.lock:
            if job.data["status"] not in {"queued", "running"}:
                raise HTTPException(409, "Job cannot be paused in its current state")
            job.pause_requested.set()
            job.resume_event.clear()
            job.data["status"] = "paused"
            return job.snapshot()

    @app.post("/api/v1/leveling/jobs/{job_id}/resume", dependencies=[Depends(authorize)])
    def resume(job: Job = Depends(find)):
        with job.lock:
            if job.data["status"] != "paused":
                raise HTTPException(409, "Job is not paused")
            job.pause_requested.clear()
            job.resume_event.set()
            job.data["status"] = "running"
            return job.snapshot()

    @app.post("/api/v1/leveling/jobs/{job_id}/confirm")
    def confirm(job: Job = Depends(find)):
        with job.lock:
            if job.data["status"] != "waiting_adjustment" or job.result["adjustment_diff_mm"] > 0.03:
                raise HTTPException(409, "Adjust right C2 to <= 0.03 mm first")
            job.confirmed = True
            return job.snapshot()

    return app
