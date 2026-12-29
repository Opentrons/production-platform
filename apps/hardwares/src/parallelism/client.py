from __future__ import annotations

import time
from ipaddress import IPv4Address
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import requests


TESTS = ("z_leveling_test", "ch8_leveling_test", "ch96_leveling_test", "gripper_leveling_test")


class ParallelismClientError(RuntimeError):
    pass


@dataclass(frozen=True)
class ParallelismJob:
    job_id: str
    status: str
    result: dict[str, Any]
    error: str = ""

    @classmethod
    def from_payload(cls, payload: dict[str, Any]) -> "ParallelismJob":
        job_id = str(payload.get("job_id") or "").strip()
        if not job_id:
            raise ParallelismClientError("Controller returned a job without an id")
        return cls(job_id, str(payload.get("status") or "unknown"), payload.get("result") or {}, str(payload.get("error") or ""))


class ParallelismClient:
    def __init__(self, device_ip: str, port: int = 8080, timeout: float = 15.0, *, api_key: str = "") -> None:
        if not 1 <= port <= 65535 or timeout <= 0:
            raise ValueError("invalid port or timeout")
        self.base_url = f"http://{IPv4Address(device_ip.strip())}:{port}"
        self.timeout = timeout
        self.api_key = api_key

    def health(self) -> dict[str, Any]:
        return self._request("GET", "/health")

    def start_leveling(
        self, *, robot_ip: str, test: str, robot_sn: str = "", operator_name: str = "", max_attempts: int = 3,
    ) -> ParallelismJob:
        if test not in TESTS or type(max_attempts) is not int or not 1 <= max_attempts <= 3:
            raise ValueError("unsupported profile or max_attempts")
        payload = {
            "robot_ip": str(IPv4Address(robot_ip.strip())), "robot_sn": robot_sn.strip(),
            "operator_name": operator_name.strip(), "test": test, "max_attempts": max_attempts,
        }
        return ParallelismJob.from_payload(self._request("POST", "/api/v1/leveling/run", payload, expected={202}))

    def _job(self, job_id: str, action: str = "") -> ParallelismJob:
        if not job_id.isascii() or not job_id.replace("-", "").isalnum():
            raise ValueError("invalid job id")
        path = f"/api/v1/leveling/jobs/{job_id}{action}"
        job = ParallelismJob.from_payload(self._request("POST" if action else "GET", path))
        if job.job_id != job_id:
            raise ParallelismClientError("unexpected job id")
        return job

    def get_job(self, job_id: str) -> ParallelismJob:
        return self._job(job_id)

    def confirm_adjustment(self, job_id: str) -> ParallelismJob:
        return self._job(job_id, "/confirm")

    def cancel(self, job_id: str) -> ParallelismJob:
        return self._job(job_id, "/cancel")

    def wait_for_job(
        self, job_id: str, *, poll_interval: float = 0.5, timeout: float = 1830.0,
        on_adjustment: Callable[[float], bool] | None = None,
    ) -> ParallelismJob:
        if poll_interval <= 0 or timeout <= 0:
            raise ValueError("poll_interval and timeout must be positive")
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            job = self.get_job(job_id)
            if job.status in {"failed", "cancelled"}:
                raise ParallelismClientError(job.error or job.status)
            if job.status == "succeeded":
                return job
            if job.status == "waiting_adjustment":
                if not on_adjustment:
                    return job
                if on_adjustment(job.result["adjustment_diff_mm"]):
                    self.confirm_adjustment(job_id)
            time.sleep(poll_interval)
        raise TimeoutError(f"parallelism job timed out: {job_id}")

    def _request(self, method: str, path: str, payload: dict[str, Any] | None = None, expected: set[int] | None = None) -> dict[str, Any]:
        if path != "/health" and not self.api_key:
            raise ParallelismClientError("Set PARALLELISM_API_KEY for this controller")
        headers = {"X-Device-Key": self.api_key} if path != "/health" else {}
        try:
            response = requests.request(
                method, self.base_url + path, json=payload, headers=headers, timeout=self.timeout, allow_redirects=False,
            )
        except requests.RequestException as exc:
            raise ParallelismClientError(f"Controller request failed: {exc}") from exc
        try:
            body = response.json()
        except ValueError as exc:
            raise ParallelismClientError(f"Controller returned non-JSON HTTP {response.status_code}") from exc
        if not isinstance(body, dict):
            raise ParallelismClientError("invalid response from controller")
        expected_codes = expected or {200}
        if response.status_code not in expected_codes:
            raise ParallelismClientError(body.get("error", f"Controller HTTP {response.status_code}"))
        return body
