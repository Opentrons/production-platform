from __future__ import annotations

import csv
import io
import json
import shlex
import signal
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from modules.ot3_pmi import runner, artifacts
from modules.ot3_pmi.reports import MODES, STAGES
from test_aging_workspace import csv_bytes
from test_ot3_pmi_automation import environment, high_csv, IP

LEGACY = "run-26-12-07-00-00-00"
RUN = "run-26-12-07-01-02-03-abcdef12"


@pytest.fixture
def wrapper(monkeypatch, tmp_path):
    root = tmp_path / "testing_data" / "gantry-z-lifetime-test"
    logs = tmp_path / "logs"
    monkeypatch.setattr(runner, "ROOT", root)
    monkeypatch.setattr(runner, "LOGS", logs)
    monkeypatch.setattr(artifacts, "ROOT", root)
    monkeypatch.setattr(runner, "_robot_name", lambda: "RL1")
    monkeypatch.setattr(runner, "_running_tests", lambda: [])
    return root, logs


def config(mode=MODES[0]):
    return dict(run_id=RUN, mode=mode, phase=STAGES[0], cycles=3, device="RL1", automatic=True)


def fake_child(monkeypatch, root, mode=MODES[0], code=0, partial=False, cancel=False):
    calls = []

    class Child:
        def __init__(self, args, **kwargs):
            calls.append(args)
            assert args[1:3] == ["-u", "-m"]
            assert "--expected-name" not in args and "--no-auto-upload" not in args
            path = (
                root / LEGACY / f"gantry-z-lifetime-test_{LEGACY}_{mode}_robot-RL1_progress-1_4.csv"
            )
            path.parent.mkdir(parents=True, exist_ok=True)
            content = high_csv() if mode == MODES[1] else csv_bytes()
            if partial:
                content = b"\n".join(content.splitlines()[:-1]) + b"\n"
            path.write_bytes(content)
            self.returncode = None

        def poll(self):
            return self.returncode

        def send_signal(self, number):
            assert number == signal.SIGINT

        def wait(self):
            if cancel:
                signal.raise_signal(signal.SIGTERM)
            self.returncode = code
            return code

    monkeypatch.setattr(runner.subprocess, "Popen", Child)
    return calls


@pytest.mark.parametrize("mode", MODES)
def test_existing_scripts_produce_verifiable_results_without_robot_code_files(
    wrapper, monkeypatch, mode
):
    root, logs = wrapper
    calls = fake_child(monkeypatch, root, mode)
    settings=config(mode)
    settings["run_dir"]=str(logs/"managed"/RUN)
    assert runner.run(settings) == 0
    record = json.loads((root / "results" / (RUN + ".json")).read_text())
    assert record["state"] == "success" and record["runner"] == "platform_file"
    assert record["csv_run_id"] == LEGACY and record["completed_cycles"] == 3
    assert json.loads((Path(settings["run_dir"])/"status.json").read_text())==record
    artifacts.validate_result(record)
    assert calls[0][3] == runner.MODULES[mode]
    assert not list(root.rglob("*.py")) and not list(logs.rglob("*.py"))


@pytest.mark.parametrize("options", [dict(code=1), dict(partial=True), dict(cancel=True)])
def test_failure_partial_data_and_cancellation_never_publish_success(wrapper, monkeypatch, options):
    root, logs = wrapper
    fake_child(monkeypatch, root, **options)
    assert runner.run(config()) != 0
    record = json.loads((root / "results" / (RUN + ".json")).read_text())
    assert record["state"] != "success" and record["sha256"] is None
    with pytest.raises(ValueError):
        artifacts.validate_result(record)


def test_existing_process_blocks_before_touching_current_console_log(wrapper, monkeypatch):
    root, logs = wrapper
    logs.mkdir()
    log = logs / "gantry_z_low_throughput.log"
    log.write_text("existing run")
    monkeypatch.setattr(runner, "_running_tests", lambda: [123])
    monkeypatch.setattr(
        runner.subprocess, "Popen", lambda *_a, **_k: pytest.fail("Second test must not start")
    )
    assert runner.run(config()) != 0 and log.read_text() == "existing run"


def test_launch_is_self_contained_bounded_and_has_valid_shell_syntax():
    import subprocess

    command, metadata = runner.launch_command(MODES[0], 12500, STAGES[0], "RL1")
    assert len(command) < 20000
    assert (
        subprocess.run(["sh", "-n"], input=command, text=True, capture_output=True).returncode == 0
    )
    tokens = shlex.split(command)
    inner = tokens[tokens.index("-lc") + 1]
    arguments = shlex.split(inner)
    assert "-c" not in arguments
    assert arguments[arguments.index("-u") + 1] == metadata["run_dir"] + "/runner.py"
    assert metadata["run_dir"].startswith("/data/logs/aging-validation/ot3-pmi/")
    assert "/opt/" not in command
    assert json.loads(arguments[-1]) == metadata


def test_tracked_launch_api_captures_parameters_and_reuses_command_on_retry(
    environment, monkeypatch
):
    from api.routers import ot3_pmi
    from modules.auth.dependencies import require_platform_access

    e = environment
    monkeypatch.setattr(ot3_pmi, "pmi_monitor", lambda: e.service.monitor)
    monkeypatch.setattr("modules.ot3_pmi.automation.pmi_automation", lambda: e.service)
    monkeypatch.setattr(e.service, "start", lambda: None)
    calls = []

    def execute(**kwargs):
        calls.append(kwargs)
        return dict(results=[dict(ip=IP, success=True)], total=1, success_count=1, failed_count=0)

    monkeypatch.setattr(
        "modules.aging_validation.scripts.script_runner", lambda: SimpleNamespace(execute=execute)
    )
    app = FastAPI()
    app.include_router(ot3_pmi.router)
    app.dependency_overrides[require_platform_access] = lambda: SimpleNamespace(id="alice")
    client = TestClient(app)
    url = "/production/aging-validation/ot3-pmi/automation/launch"
    payload = dict(
        request_key="one-request",
        ips=[IP],
        mode=MODES[0],
        phase=STAGES[0],
        cycles=12500,
        automatic=True,
    )
    assert client.post(url, json=payload).status_code == 202
    assert client.post(url, json=payload).status_code == 202
    assert len(e.service.public()["tasks"]) == 1
    assert e.service.public()["tasks"][0]["state"] == "queued"
    assert not calls
    assert e.service.public()["policies"][0]["enabled"]
    changed = {**payload, "cycles": 12501}
    assert client.post(url, json=changed).status_code == 409
    assert client.post(url, json={**payload, "mode": "bad"}).status_code == 422
    count = len(calls)
    assert client.post(url, json={**payload, "ips": [IP, "192.168.6.99"]}).status_code == 409
    assert len(calls) == count


@pytest.mark.parametrize('spawn_fails', [False, True])
def test_running_is_published_only_after_child_start(wrapper, monkeypatch, spawn_fails):
    root, _ = wrapper
    fake_child(monkeypatch, root)
    original_spawn = runner.subprocess.Popen
    states = []
    publish = runner._publish
    def capture(path, record, settings):
        states.append(record['state'])
        publish(path, record, settings)
    def spawn(*args, **kwargs):
        assert states == ['starting']
        if spawn_fails:
            raise OSError('cannot spawn child')
        return original_spawn(*args, **kwargs)
    monkeypatch.setattr(runner, '_publish', capture)
    monkeypatch.setattr(runner.subprocess, 'Popen', spawn)
    code = runner.run(config())
    assert states == (['starting', 'failed'] if spawn_fails else ['starting', 'running', 'success'])
    assert (code != 0) == spawn_fails
