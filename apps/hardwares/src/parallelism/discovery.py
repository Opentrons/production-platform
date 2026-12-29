from __future__ import annotations

import ipaddress
import json
import socket
import time
from dataclasses import dataclass


DISCOVERY_PORT = 4210
DISCOVERY_REQUEST = b"PARALLELISM_DISCOVERY_V1"


@dataclass(frozen=True)
class ParallelismDevice:
    ip: str
    device_id: str
    firmware: str
    model: str
    capabilities: tuple[str, ...]

    @classmethod
    def from_payload(cls, payload: dict, source_ip: str) -> "ParallelismDevice":
        if not isinstance(payload, dict) or payload.get("protocol") != "parallelism-discovery-v1":
            raise ValueError("unsupported parallelism discovery response")
        ip = str(payload.get("ip") or source_ip)
        if ip != source_ip or not isinstance(payload.get("capabilities", []), list):
            raise ValueError("invalid controller response")
        ipaddress.IPv4Address(ip)
        device_id = str(payload.get("device_id") or "").strip()
        if not device_id:
            raise ValueError("parallelism discovery response has no device id")
        return cls(
            ip=ip,
            device_id=device_id,
            firmware=str(payload.get("firmware") or "unknown"),
            model=str(payload.get("model") or "unknown"),
            capabilities=tuple(str(item) for item in payload.get("capabilities", [])),
        )


def _broadcast_address(network: str) -> str:
    subnet = ipaddress.ip_network(network, strict=False)
    if subnet.version != 4:
        raise ValueError("parallelism discovery currently supports IPv4 networks only")
    return str(subnet.broadcast_address)


def discover_parallelism_devices(network: str = "192.168.6.0/24", timeout: float = 1.0) -> list[ParallelismDevice]:
    """Discover parallelism controllers on one fixed IPv4 production subnet."""
    if timeout <= 0:
        raise ValueError("timeout must be positive")
    address = _broadcast_address(network)
    devices: dict[str, ParallelismDevice] = {}
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        deadline = time.monotonic() + timeout
        sock.sendto(DISCOVERY_REQUEST, (address, DISCOVERY_PORT))
        subnet = ipaddress.ip_network(network, strict=False)
        while (remaining := deadline - time.monotonic()) > 0:
            sock.settimeout(remaining)
            try:
                data, source = sock.recvfrom(4096)
                if source[1] != DISCOVERY_PORT or ipaddress.IPv4Address(source[0]) not in subnet:
                    continue
            except socket.timeout:
                break
            try:
                payload = json.loads(data.decode("utf-8"))
                device = ParallelismDevice.from_payload(payload, source[0])
            except (UnicodeDecodeError, json.JSONDecodeError, ValueError, TypeError):
                continue
            devices[device.device_id] = device
    return sorted(devices.values(), key=lambda device: (device.ip, device.device_id))
