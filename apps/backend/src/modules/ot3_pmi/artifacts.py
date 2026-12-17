"""Read Gantry completion records and immutable CSV artifacts over existing SSH auth."""

from __future__ import annotations

import hashlib
import json
import math
import re
import stat
import time
from pathlib import PurePosixPath

from modules.aging_validation.ot3_download import aging_ssh_client
from modules.ot3_pmi.reports import MODES
from modules.ot3_pmi.uploads import MAX_SIZE, validate_csv

ROOT = PurePosixPath("/data/testing_data/gantry-z-lifetime-test")
RUN_ID = re.compile(r"run-\d{2}(?:-\d{2}){5}-[a-f0-9]{8}")
PROGRESS = {
    "1_4": "1/4 Lifetime",
    "1_2": "1/2 Lifetime",
    "3_4": "3/4 Lifetime",
    "1_1": "1 Lifetime",
}


def validate_result(result, *, completed=True, now=None):
    if (
        not isinstance(result, dict)
        or result.get("schema_version") != 1
        or result.get("test_type") != "ot3_pmi"
    ):
        raise ValueError("invalid_result_schema")
    if not RUN_ID.fullmatch(str(result.get("run_id", ""))):
        raise ValueError("invalid_run_id")
    if result.get("mode") not in MODES or result.get("phase") != PROGRESS.get(
        result.get("progress")
    ):
        raise ValueError("result_stage_or_mode_mismatch")
    if not isinstance(result.get("device"), str) or not result["device"].strip():
        raise ValueError("result_device_missing")
    target, count = result.get("target_cycles"), result.get("completed_cycles")
    if (
        type(target) is not int
        or not 1 <= target <= 1000000
        or type(count) is not int
        or not 0 <= count <= target
    ):
        raise ValueError("result_cycle_count_mismatch")
    started = result.get("started_at")
    if type(started) not in (int, float) or not math.isfinite(started) or started <= 0:
        raise ValueError("invalid_result_time")
    if completed:
        ended = result.get("finished_at")
        if (
            type(ended) not in (int, float)
            or not math.isfinite(ended)
            or not started <= ended <= (time.time() if now is None else now) + 300
        ):
            raise ValueError("invalid_result_time")
        if (
            result.get("state") != "success"
            or result.get("exit_code") != 0
            or count != target
            or result.get("simulated") is not False
        ):
            raise ValueError("run_not_successful")
        if not re.fullmatch(r"[a-f0-9]{64}", str(result.get("sha256", ""))):
            raise ValueError("invalid_result_checksum")
        if type(result.get("size")) is not int or not 0 < result["size"] <= MAX_SIZE:
            raise ValueError("file_too_large_or_empty")
        path = PurePosixPath(str(result.get("path", "")))
        csv_run = result.get("csv_run_id", result["run_id"])
        if result.get("runner") in ("platform_wrapper", "platform_file"):
            if not re.fullmatch(r"run-\d{2}(?:-\d{2}){5}(?:-[a-f0-9]{8})?", str(csv_run)):
                raise ValueError("invalid_csv_run_id")
        elif csv_run != result["run_id"]:
            raise ValueError("invalid_csv_run_id")
        prefix = f"gantry-z-lifetime-test_{csv_run}_{result['mode']}_robot-"
        if (
            path.parent != ROOT / csv_run
            or not path.name.startswith(prefix)
            or not path.name.endswith(f"_progress-{result['progress']}.csv")
            or ".." in path.parts
        ):
            raise ValueError("result_path_mismatch")
    return result


def regular(sftp, path, limit):
    info = sftp.lstat(str(path))
    if not stat.S_ISREG(info.st_mode) or not 0 < info.st_size <= limit:
        raise ValueError("invalid_remote_file")
    return info


def scan_results(ip, since):
    ssh = aging_ssh_client(ip)
    ssh.TIMEOUT = 6
    with ssh.connect() as (_, sftp):
        sftp.get_channel().settimeout(8)
        folder = ROOT / "results"
        try:
            info = sftp.lstat(str(folder))
        except FileNotFoundError:
            return []
        if not stat.S_ISDIR(info.st_mode):
            raise ValueError("invalid_results_directory")
        entries = sftp.listdir_attr(str(folder))
        if len(entries) > 5000:
            raise ValueError("too_many_result_records")
        result = []
        for entry in entries:
            if (
                not entry.filename.endswith(".json")
                or not RUN_ID.fullmatch(entry.filename[:-5])
                or entry.st_mtime < since
            ):
                continue
            path = folder / entry.filename
            regular(sftp, path, 65536)
            with sftp.open(str(path), "rb") as stream:
                record = json.loads(stream.read(65537))
            if record.get("run_id") != entry.filename[:-5]:
                raise ValueError("result_identity_mismatch")
            result.append(record)
        return result


def read_result_csv(ip, result):
    validate_result(result)
    ssh = aging_ssh_client(ip)
    ssh.TIMEOUT = 6
    with ssh.connect() as (_, sftp):
        sftp.get_channel().settimeout(15)
        # Verify the immutable terminal record again before downloading.
        record_path = ROOT / "results" / (result["run_id"] + ".json")
        regular(sftp, record_path, 65536)
        with sftp.open(str(record_path), "rb") as stream:
            current = json.loads(stream.read(65537))
        if current != result:
            raise ValueError("result_changed")
        path = PurePosixPath(result["path"])
        directory = sftp.lstat(str(path.parent))
        if not stat.S_ISDIR(directory.st_mode):
            raise ValueError("invalid_run_directory")
        before = regular(sftp, path, MAX_SIZE)
        if before.st_size != result["size"]:
            raise ValueError("output_size_mismatch")
        with sftp.open(str(path), "rb") as stream:
            content = stream.read(MAX_SIZE + 1)
        after = regular(sftp, path, MAX_SIZE)
        if (before.st_size, before.st_mtime) != (after.st_size, after.st_mtime) or len(
            content
        ) != result["size"]:
            raise ValueError("output_changed_during_download")
    if hashlib.sha256(content).hexdigest() != result["sha256"]:
        raise ValueError("remote_checksum_mismatch")
    validate_csv(content, result["device"], result["mode"], result["target_cycles"])
    return content
