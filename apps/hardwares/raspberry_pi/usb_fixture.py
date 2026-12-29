from contextlib import ExitStack
from math import isfinite
from pathlib import Path

from serial.tools import list_ports

from devices.laser_stj_10_m0 import GET_MOUNT, LaserSensor
from leveling_testing.type import Mount


def usb_ports() -> list[str]:
    return sorted(
        port.device for port in list_ports.comports()
        if port.vid is not None or port.device.startswith(("/dev/ttyUSB", "/dev/ttyACM"))
    )


def read_mount(laser: LaserSensor) -> Mount:
    aliases = {"L": Mount.LEFT, "LEFT": Mount.LEFT, "R": Mount.RIGHT, "RIGHT": Mount.RIGHT}
    for _ in range(3):
        reply = laser.serial.write_and_get_buffer(GET_MOUNT, delay=3).decode("ascii", errors="replace").upper()
        if "ADS1115" in reply or "WRONG" in reply:
            continue
        mount = aliases.get(reply.rsplit(":", 1)[-1].strip())
        if mount:
            return mount
    raise ValueError("无法通过 GetMount 识别左右治具")


def open_fixtures(ports: list[str], expected: list[Mount]) -> dict[Mount, LaserSensor]:
    available = usb_ports()
    devices = [str(Path(port).resolve()) for port in ports] or available
    if len(devices) != len(expected) or len(set(devices)) != len(expected):
        raise ValueError(f"需要 {len(expected)} 个不同的 USB 治具，请用 --port 指定。可用串口：{available}")
    if not set(devices).issubset(available):
        raise ValueError(f"指定的 USB 串口未连接，可用串口：{available}")

    fixtures = {}
    with ExitStack() as opened:
        for device in devices:
            laser = LaserSensor()
            laser.init_device(select_default=device)
            opened.callback(laser.close)
            mount = read_mount(laser) if len(expected) == 2 else Mount.LEFT
            if mount not in expected or mount in fixtures:
                raise ValueError(f"治具方向错误或重复：{device} ({mount.value})")
            readings = laser.read_sensor_low(show_distance=True)
            if not readings or not all(isfinite(value) for value in readings.values()):
                raise ValueError(f"治具未返回有效的 GetVolt 数据：{device}")
            fixtures[mount] = laser
        opened.pop_all()
    return fixtures
