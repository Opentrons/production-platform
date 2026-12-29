from __future__ import annotations

import json
import socket
from unittest.mock import Mock, patch

import pytest

from parallelism.client import ParallelismClient, ParallelismClientError
from parallelism.discovery import ParallelismDevice, discover_parallelism_devices


def test_discovery_rejects_unknown_protocol_and_keeps_device_ip() -> None:
    with pytest.raises(ValueError):
        ParallelismDevice.from_payload({"protocol": "other"}, "192.168.6.20")
    device = ParallelismDevice.from_payload(
        {"protocol": "parallelism-discovery-v1", "device_id": "pi-001", "model": "Raspberry Pi"},
        "192.168.6.20",
    )
    assert device.ip == "192.168.6.20"
    assert device.model == "Raspberry Pi"


def test_discovery_broadcasts_to_requested_subnet_and_deduplicates() -> None:
    replies = [json.dumps({"protocol": "parallelism-discovery-v1", "device_id": "same", "ip": "192.168.6.42"}).encode()]
    with patch("parallelism.discovery.socket.socket") as socket_factory:
        sock = socket_factory.return_value.__enter__.return_value
        sock.recvfrom.side_effect = [(replies[0], ("192.168.6.42", 4210)), socket.timeout]
        devices = discover_parallelism_devices("192.168.6.0/24", timeout=0.2)
    sock.sendto.assert_called_once_with(b"PARALLELISM_DISCOVERY_V1", ("192.168.6.255", 4210))
    assert [device.device_id for device in devices] == ["same"]


@pytest.mark.parametrize("profile", ["z", "ch8", "ch96", "gripper"])
def test_start_leveling_uses_controller_profiles(profile) -> None:
    client = ParallelismClient("192.168.6.42", api_key="device-key")
    response = Mock(status_code=202)
    response.json.return_value = {"job_id": "job-1", "status": "queued"}
    with patch("parallelism.client.requests.request", return_value=response) as request:
        job = client.start_leveling(robot_ip="192.168.6.1", robot_sn="FLX", test=f"{profile}_leveling_test")
    assert job.job_id == "job-1"
    payload = request.call_args.kwargs["json"]
    assert payload["test"] == f"{profile}_leveling_test"
    assert "points" not in payload and "mount" not in payload
    assert request.call_args.kwargs["headers"]["X-Device-Key"] == "device-key"


def test_failed_job_is_reported_without_retrying() -> None:
    client = ParallelismClient("192.168.6.42", api_key="device-key")
    response = Mock(status_code=200)
    response.json.return_value = {"job_id": "job-1", "status": "failed", "error": "sensor offline"}
    with patch("parallelism.client.requests.request", return_value=response):
        with pytest.raises(ParallelismClientError, match="sensor offline"):
            client.wait_for_job("job-1")


def test_screw_adjustment_requires_explicit_confirmation():
    client = ParallelismClient("192.168.6.42", api_key="device-key")
    response = Mock(status_code=200)
    response.json.return_value = {"job_id": "job-1", "status": "waiting_adjustment", "result": {"adjustment_diff_mm": 0.02}}
    with patch("parallelism.client.requests.request", return_value=response) as request:
        assert client.wait_for_job("job-1").status == "waiting_adjustment"
        assert request.call_count == 1
        client.confirm_adjustment("job-1")
        assert request.call_args.args[1].endswith("/jobs/job-1/confirm")
        client.cancel("job-1")
        assert request.call_args.args[1].endswith("/jobs/job-1/cancel")


def test_discovery_ignores_untrusted_responses():
    with patch("parallelism.discovery.socket.socket") as factory:
        sock = factory.return_value.__enter__.return_value
        reply = json.dumps({"protocol": "parallelism-discovery-v1", "device_id": "pi-001", "ip": "192.168.6.40"}).encode()
        sock.recvfrom.side_effect = [
            (b"[]", ("192.168.6.42", 4210)), (reply, ("192.168.6.41", 4210)),
            (reply, ("192.168.7.40", 4210)), socket.timeout,
        ]
        assert discover_parallelism_devices() == []
