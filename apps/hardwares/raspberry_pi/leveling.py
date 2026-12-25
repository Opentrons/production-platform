from pathlib import Path
import time

from leveling_testing.fixture.reader import Reader
from leveling_testing.type import Direction, Mount, SlotName

from leveling_testing.leveling_8ch_pipette import CH8_Leveling
from leveling_testing.leveling_96ch_pipette import CH96_Leveling
from leveling_testing.leveling_gripper import Gripper_Leveling
from leveling_testing.leveling_z_stage import Z_Leveling

from .usb_fixture import open_fixtures


class PiFixtures:
    job = None

    def update_slot_config(self, test_name, mount, slot_name, direction):
        super().update_slot_config(test_name, mount, slot_name, direction)
        if self.job:
            self.job.direction = direction.value

    def build_reader(self):
        if self.simulate:
            return super().build_reader()
        if not all(self.lasers.get(mount) for mount in self.expected_mounts):
            self.lasers = open_fixtures(self.ports, self.expected_mounts)

    def read_sensor(self, delay=6):
        if not self.job:
            return super().read_sensor(delay=0 if self.simulate else delay)
        self.job.check()
        if not self.simulate:
            self.job.cancelled.wait(delay)
            self.job.check()
        return Reader.read_sensor(self.require_laser(), delay=0)

    async def _hardware(self, action, func):
        if not self.job:
            return await super()._hardware(action, func)
        self.job.check()
        self.job.log(action)
        return await func()

    async def run_leveling_trials(self, spec, max_attempts=3):
        self.attempt = 0
        if self.job:
            max_attempts = self.job.request.max_attempts
        await super().run_leveling_trials(spec, max_attempts)

    async def move_to_slot(self, calibration_func_callback=None):
        if self.job:
            self.attempt = getattr(self, "attempt", 0) + 1
            self.job.progress(self.slot_config, self.attempt)
            self.correction = 0
            self.read_count = 0
        return await super().move_to_slot(calibration_func_callback)

    def read_default_distance(self):
        distance = super().read_default_distance()
        if self.job:
            self.read_count += 1
            self.correction += abs(distance - 30)
            if not self.correction <= 5 or (self.read_count > 6 and abs(distance - 30) >= 0.1):
                raise ValueError("Calibration outside adjustment limits")
        return distance

    def show_result(self, result, difference, with_compensation):
        super().show_result(result, difference, with_compensation)
        if self.job and with_compensation:
            self.job.measure(self.slot_config, self.attempt, difference, self.spec, result)


class ZStage(PiFixtures, Z_Leveling):
    async def judge_z_stage(self):
        if not self.job or self.simulate:
            return await super().judge_z_stage()
        await self.init_slot(self.test_name, Mount.RIGHT, SlotName.C2, Direction.Z)
        self.laser = self.lasers[Mount.RIGHT]
        await self.move_to_slot(self.calibration_callback)
        while True:
            self.reader_handler(self.read_sensor(delay=0))
            _, difference = self.apply_compensation()
            if self.job.adjust(difference):
                return
            time.sleep(0.5)


class EightChannel(PiFixtures, CH8_Leveling):
    pass


class NinetySixChannel(PiFixtures, CH96_Leveling):
    pass


class Gripper(PiFixtures, Gripper_Leveling):
    pass


TESTS = {"z": ZStage, "ch8": EightChannel, "ch96": NinetySixChannel, "gripper": Gripper}


async def run_test(
    test: str, robot_ip: str, robot_sn: str, operator_name: str,
    ports: list[str], output_dir: Path, simulate: bool, job=None,
) -> str:
    directory = output_dir / "simulation" if simulate else output_dir
    workflow = TESTS[test](robot_ip, script_dir=str(directory), simulate=simulate)
    workflow.robot_sn = robot_sn
    workflow.operator_name = operator_name
    workflow.ports = ports
    workflow.job = job
    if not simulate:
        workflow.build_reader()
    await workflow.run()
    if job is not None:
        try:
            job.report_csv = Path(workflow.report.file_name).read_bytes().decode("utf-8")
        except (OSError, UnicodeError) as exc:
            job.log(f"CSV unavailable: {exc}")
    return workflow.report.final_status


async def run_tests(
    selected: str, robot_ip: str, robot_sn: str, operator_name: str,
    ports: list[str], output_dir: Path, simulate: bool,
) -> str:
    if selected == "all" and not simulate:
        raise ValueError("实机测试必须逐项执行")
    names = tuple(TESTS) if selected == "all" else (selected,)
    statuses = [
        await run_test(name, robot_ip, robot_sn, operator_name, ports, output_dir, simulate)
        for name in names
    ]
    return "PASS" if statuses and all(status == "PASS" for status in statuses) else "FAIL"
