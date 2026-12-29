from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from leveling_testing.type import Mount
from raspberry_pi import usb_fixture


def test_ignore_onboard_uart(monkeypatch):
    ports = [SimpleNamespace(device=f"/dev/{name}", vid=None) for name in ("ttyUSB1", "ttyS0", "ttyACM0")]
    monkeypatch.setattr(usb_fixture.list_ports, "comports", lambda: ports)
    assert usb_fixture.usb_ports() == ["/dev/ttyACM0", "/dev/ttyUSB1"]


@pytest.fixture
def lasers(monkeypatch):
    sensors = [Mock(), Mock()]
    for sensor in sensors:
        sensor.read_sensor_low.return_value = {0: 30.0, 1: 30.01}
    monkeypatch.setattr(usb_fixture, "usb_ports", lambda: ["/dev/ttyUSB0", "/dev/ttyUSB1"])
    monkeypatch.setattr(usb_fixture, "LaserSensor", Mock(side_effect=sensors))
    return sensors


def test_single_fixture_skips_mount_probe(lasers):
    selected = usb_fixture.open_fixtures(["/dev/ttyUSB1"], [Mount.LEFT])
    assert selected == {Mount.LEFT: lasers[0]}
    lasers[0].init_device.assert_called_once_with(select_default="/dev/ttyUSB1")
    lasers[0].serial.write_and_get_buffer.assert_not_called()
    lasers[0].read_sensor_low.assert_called_once_with(show_distance=True)


def test_reject_ambiguous_single_fixture(lasers):
    with pytest.raises(ValueError):
        usb_fixture.open_fixtures([], [Mount.LEFT])
    lasers[0].init_device.assert_not_called()


def test_dual_mounts_independent_of_usb_order(lasers):
    lasers[0].serial.write_and_get_buffer.side_effect = [b"ERROR", b"Mount: R\r\n"]
    lasers[1].serial.write_and_get_buffer.return_value = b"LEFT"
    selected = usb_fixture.open_fixtures([], [Mount.LEFT, Mount.RIGHT])
    assert selected == {Mount.RIGHT: lasers[0], Mount.LEFT: lasers[1]}
    assert lasers[0].serial.write_and_get_buffer.call_count == 2
    for sensor in lasers:
        sensor.close.assert_not_called()


def test_duplicate_mounts_close_both_ports(lasers):
    for sensor in lasers:
        sensor.serial.write_and_get_buffer.return_value = b"L"
    with pytest.raises(ValueError, match="重复"):
        usb_fixture.open_fixtures([], [Mount.LEFT, Mount.RIGHT])
    for sensor in lasers:
        sensor.close.assert_called_once()
