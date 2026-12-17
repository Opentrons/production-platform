"""Per-task Gantry runner, installed only in the task's writable data directory.

The existing Gantry test modules remain unchanged. The backend installs this
standard-library-only auxiliary file when the user starts a new task.
"""

from __future__ import annotations

import csv
import fcntl
import hashlib
import json
import os
import re
import shlex
import signal
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

ROOT = Path("/data/testing_data/gantry-z-lifetime-test")
LOGS = Path("/data/logs")
MODULES = {
    "low_throughput": "hardware_testing.scripts.gantry_z_low_throughput",
    "high_throughput_1000": "hardware_testing.scripts.gantry_z_high_throughput",
}
PHASES = {"1/4 Lifetime": "1_4", "1/2 Lifetime": "1_2", "3/4 Lifetime": "3_4", "1 Lifetime": "1_1"}


def _save(path, record):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".tmp")
    with temp.open("w") as stream:
        json.dump(record, stream, allow_nan=False)
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(temp, path)


def _publish(manifest, record, config):
    _save(manifest, record)
    if config.get("run_dir"):
        _save(Path(config["run_dir"]) / "status.json", record)


def _process_identity():
    try:
        return dict(
            birth=Path("/proc/self/stat").read_text().rsplit(")", 1)[1].split()[19],
            boot_id=Path("/proc/sys/kernel/random/boot_id").read_text().strip(),
        )
    except FileNotFoundError:
        return dict(birth=None, boot_id=None)


def _robot_name():
    for line in Path("/etc/machine-info").read_text().splitlines():
        if line.startswith("PRETTY_HOSTNAME="):
            return shlex.split(line.split("=", 1)[1])[0]
    raise ValueError("Robot name is missing")


def _running_tests():
    if not Path("/proc").exists():
        return []
    running = []
    for pid in Path("/proc").iterdir():
        if not pid.name.isdigit() or int(pid.name) == os.getpid():
            continue
        try:
            args = (pid / "cmdline").read_bytes().decode().strip("\0").split("\0")
        except (OSError, UnicodeError):
            continue
        if any(args[i] == "-m" and args[i + 1] in MODULES.values() for i in range(len(args) - 1)):
            running.append(int(pid.name))
    return running


def _csv_files():
    files = list(ROOT.glob("run-*/*.csv"))
    if len(files) > 10000:
        raise ValueError("Too many CSV files to identify the new run safely")
    return {str(p) for p in files}


def _artifact(before, config):
    label = re.sub(r"[^\w-]+", "-", config["device"]).strip("-_") or "UNKNOWN"
    suffix = f"_{config['mode']}_robot-{label}_progress-{PHASES[config['phase']]}.csv"
    matches = [Path(p) for p in _csv_files() - before if p.endswith(suffix)]
    if len(matches) != 1:
        raise ValueError("New result CSV is missing or ambiguous")
    path = matches[0]
    if path.is_symlink() or path.parent.is_symlink():
        raise ValueError("Symbolic CSV path is not allowed")
    with path.open("r+b") as stream:
        os.fsync(stream.fileno())
        content = stream.read()
    with path.open(newline="", encoding="utf-8-sig") as stream:
        rows = list(csv.reader(stream))
    if (
        len(rows) < 11
        or rows[0][:2] != ["Robot Name", config["device"]]
        or rows[1][:2] != ["Test Configuration", config["mode"]]
    ):
        raise ValueError("CSV device or mode does not match this run")
    if rows[9][0].strip().lower() != "cycle" or len(rows[10:]) != config["cycles"]:
        raise ValueError("CSV has not reached the requested cycle count")
    if any(not row or row[0] != str(i) for i, row in enumerate(rows[10:], 1)):
        raise ValueError("CSV cycles are incomplete or duplicated")
    return dict(
        path=str(path),
        csv_run_id=path.parent.name,
        size=len(content),
        sha256=hashlib.sha256(content).hexdigest(),
        completed_cycles=config["cycles"],
    )


def run(config):
    ROOT.mkdir(parents=True, exist_ok=True)
    LOGS.mkdir(parents=True, exist_ok=True)
    record = dict(
        schema_version=1,
        test_type="ot3_pmi",
        runner="platform_file",
        run_id=config["run_id"],
        device=config["device"],
        mode=config["mode"],
        phase=config["phase"],
        progress=PHASES[config["phase"]],
        target_cycles=config["cycles"],
        completed_cycles=0,
        simulated=False,
        auto_upload=config["automatic"],
        started_at=time.time(),
        finished_at=None,
        state="starting",
        path=None,
        sha256=None,
        size=None,
        exit_code=None,
        error="",
        pid=os.getpid(),
        **_process_identity(),
    )
    manifest = ROOT / "results" / (config["run_id"] + ".json")
    process = None
    cancelled = False
    lock = None
    log = None
    old_handlers = {}

    def cancel(signum, frame):
        nonlocal cancelled
        cancelled = True
        if process and process.poll() is None:
            process.send_signal(signal.SIGINT)

    try:
        lock = (ROOT / ".gantry-run.lock").open("a")
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if _running_tests():
            raise ValueError("Another Gantry test process is already running")
        if _robot_name() != config["device"]:
            raise ValueError("Robot name does not match the configured report device")
        before = _csv_files()
        _publish(manifest, record, config)
        path = LOGS / (
            "gantry_z_low_throughput.log"
            if config["mode"] == "low_throughput"
            else "gantry_z_high_throughput.log"
        )
        log = path.open("wb", buffering=0)
        log.write(("Gantry Run: " + json.dumps(record) + "\n").encode())
        for signum in (signal.SIGTERM, signal.SIGINT):
            old_handlers[signum] = signal.signal(signum, cancel)

        def reset_signals():
            signal.signal(signal.SIGINT, signal.SIG_DFL)
            signal.signal(signal.SIGTERM, signal.SIG_DFL)

        process = subprocess.Popen(
            [
                sys.executable,
                "-u",
                "-m",
                MODULES[config["mode"]],
                "--cycles",
                str(config["cycles"]),
                "--progress",
                PHASES[config["phase"]],
            ],
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=subprocess.STDOUT,
            preexec_fn=reset_signals,
            pass_fds=(lock.fileno(),),
            env={
                **os.environ,
                "OT3_PMI_PARENT_LOCK_FD": str(lock.fileno()),
                "OT3_PMI_MANAGED": "1",
            },
        )
        record.update(state="running", started_at=time.time())
        _publish(manifest, record, config)
        code = process.wait()
        if cancelled:
            raise InterruptedError("Test cancelled")
        if code != 0:
            raise RuntimeError(f"Test exited with code {code}")
        record.update(_artifact(before, config))
        record.update(state="success", exit_code=0)
    except BaseException as error:
        record.update(
            state="cancelled" if cancelled else "failed",
            exit_code=130 if cancelled else 1,
            error=f"{type(error).__name__}: {error}",
            sha256=None,
            size=None,
        )
    finally:
        record.update(finished_at=time.time(), updated_at=time.time())
        _publish(manifest, record, config)
        if log:
            log.write(("Gantry Result: " + json.dumps(record) + "\n").encode())
            if record["state"] == "success":
                log.write(b"Test Completed!\n")
            os.fsync(log.fileno())
            log.close()
        for signum, handler in old_handlers.items():
            signal.signal(signum, handler)
        if lock:
            lock.close()
    print(json.dumps(record), flush=True)
    return record["exit_code"]


def launch_command(mode, cycles, phase, device, automatic=True):
    """Produce a detached launcher whose child runs the unmodified module."""
    if (
        mode not in MODULES
        or phase not in PHASES
        or type(cycles) is not int
        or not 1 <= cycles <= 1000000
    ):
        raise ValueError("invalid_parameters")
    if not device or len(device) > 100:
        raise ValueError("configure_report_machine_first")
    run_id = (
        "run-" + datetime.now(timezone.utc).strftime("%y-%m-%d-%H-%M-%S") + "-" + uuid4().hex[:8]
    )
    config = dict(
        run_id=run_id, device=device, mode=mode, phase=phase, cycles=cycles, automatic=automatic
    )
    config["run_dir"] = "/data/logs/aging-validation/ot3-pmi/" + run_id
    python = (
        "exec python3 -u "
        + shlex.quote(config["run_dir"] + "/runner.py")
        + " "
        + shlex.quote(json.dumps(config))
    )
    command = (
        "nohup bash -lc "
        + shlex.quote(python)
        + " < /dev/null > "
        + shlex.quote(config["run_dir"] + "/runner.log")
        + " 2>&1 &"
    )
    return command, config


if __name__ == "__main__":
    sys.exit(run(json.loads(sys.argv[1])))
