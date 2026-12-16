from __future__ import annotations

import io
import json
import shlex
from contextlib import contextmanager
from types import SimpleNamespace

import pytest

from modules.ot3_pmi.automation import PmiAutomation
from modules.ot3_pmi.artifacts import ROOT
from modules.ot3_pmi.reports import MODES, STAGES
from test_ot3_pmi_automation import environment, manifest, finish_job, IP


class Writer(io.StringIO):
    def __init__(self, path, files):
        super().__init__()
        self.path = path
        self.files = files

    def close(self):
        if not self.closed:
            self.files[self.path] = self.getvalue().encode()
        super().close()


class Remote:
    def __init__(self):
        self.files = {}
        self.commands = []
        self.lose_reply = False

    def get_channel(self):
        return SimpleNamespace(settimeout=lambda *_: None)

    def open(self, path, mode):
        if "w" in mode:
            return Writer(path, self.files)
        if path not in self.files:
            raise FileNotFoundError(path)
        return io.BytesIO(self.files[path])

    def posix_rename(self, source, target):
        self.files[target] = self.files.pop(source)

    def exec_command(self, command, **kwargs):
        self.commands.append(command)
        if self.lose_reply and command.startswith("nohup"):
            self.lose_reply = False
            raise OSError("SSH reply lost")
        return None, io.BytesIO(b""), io.BytesIO(b"")

    @contextmanager
    def connect(self):
        yield self, self


def managed(e, automatic=True, mode=MODES[0], phase=STAGES[0]):
    e.records.clear()
    remote = Remote()
    e.service.client_factory = lambda _: SimpleNamespace(connect=remote.connect)
    e.service.create("alice", "managed-request", [e.machine], mode, phase, 3, automatic)
    task = e.service.public()["tasks"][0]
    return remote, task


def advance(e, seconds=31):
    e.now[0] += seconds
    e.service.tick()


def status_for(e, task, state="running"):
    record = manifest(e.content, started=1001)
    run_id = task["run_id"]
    config = task["payload"]["config"]
    from modules.ot3_pmi.runner import PHASES
    record.update(mode=config["mode"], phase=config["phase"], progress=PHASES[config["phase"]])
    record.update(
        run_id=run_id,
        pid=321,
        birth="123",
        boot_id="boot-1",
        state=state,
        runner="platform_file",
        finished_at=e.now[0],
    )
    record["path"] = str(
        ROOT / run_id / f"gantry-z-lifetime-test_{run_id}_{config['mode']}_robot-RL1_progress-{record['progress']}.csv"
    )
    return record


def put_status(remote, task, record):
    remote.files[task["payload"]["config"]["run_dir"] + "/status.json"] = json.dumps(
        record
    ).encode()


def test_queued_task_writes_independent_runner_then_runs_downloads_and_uploads(environment):
    e = environment
    remote, task = managed(e)
    assert not remote.commands and task["state"] == "queued"
    advance(e)
    assert e.service.public()["tasks"][0]["state"] == "starting" and not remote.commands
    advance(e)
    run_dir = task["payload"]["config"]["run_dir"]
    assert remote.files[run_dir + "/runner.py"].startswith(b'"""Per-task Gantry runner')
    assert len([c for c in remote.commands if c.startswith("nohup")]) == 1
    assert all(not path.startswith("/opt/") for path in remote.files)
    running = status_for(e, task)
    put_status(remote, task, running)
    remote.files["/proc/321/stat"] = ("321 (python3) " + " ".join(["x"] * 19 + ["123"])).encode()
    remote.files["/proc/sys/kernel/random/boot_id"] = b"boot-1"
    advance(e)
    assert e.service.public()["tasks"][0]["state"] == "running"
    completed = status_for(e, task, "success")
    put_status(remote, task, completed)
    advance(e)
    assert e.service.public()["tasks"][0]["state"] == "running", "Remote status is checked every three minutes"
    advance(e, seconds=149)
    assert e.service.public()["tasks"][0]["state"] == "stabilizing"
    assert len(e.writes) == 1 and set(e.writes[0][1][1]) == {"'RL1'!M8", "'RL1'!N8"}
    advance(e)
    assert finish_job(e)["status"] == "success"
    advance(e)
    assert e.service.public()["tasks"][0]["state"] == "success"
    assert [kind for kind, _ in e.writes] == ["completed", "raw", "completed"]


def test_lost_launch_reply_and_server_restart_never_restarts_test(environment):
    e = environment
    remote, task = managed(e)
    advance(e)
    remote.lose_reply = True
    advance(e)
    assert len([c for c in remote.commands if c.startswith("nohup")]) == 1
    restored = PmiAutomation(
        e.service.store.path,
        monitor=e.service.monitor,
        uploads=e.uploads,
        scanner=e.service.scanner,
        reader=e.service.reader,
        clock=e.service.clock,
        root=e.service.root,
        client_factory=e.service.client_factory,
    )
    e.service = restored
    advance(e, 61)
    assert len([c for c in remote.commands if c.startswith("nohup")]) == 1
    advance(e, 61)
    current = e.service.public()["tasks"][0]
    assert (
        current["state"] == "paused"
        and current["payload"]["error"] == "launch_unconfirmed_do_not_restart"
    )
    e.service.retry(task["id"])
    advance(e)
    assert len([c for c in remote.commands if c.startswith("nohup")]) == 1


@pytest.mark.parametrize("change", ["identity", "pid", "exit"])
def test_managed_task_rejects_wrong_result_or_process_and_failed_test(environment, change):
    e = environment
    remote, task = managed(e)
    advance(e)
    advance(e)
    record = status_for(e, task)
    if change == "identity":
        record["run_id"] = "wrong"
    if change == "pid":
        record["pid"] = 0
    if change == "exit":
        record.update(state="failed", exit_code=1, error="motion_failure")
    put_status(remote, task, record)
    advance(e)
    assert e.service.public()["tasks"][0]["state"] == ("failed" if change == "exit" else "paused")
    assert not e.writes


def test_completion_without_auto_upload_is_marked_finished(environment):
    e = environment
    remote, task = managed(e, False)
    advance(e)
    advance(e)
    put_status(remote, task, status_for(e, task, "success"))
    advance(e)
    advance(e)
    assert e.service.public()["tasks"][0]["state"] == "finished"
    assert len(e.writes) == 1 and set(e.writes[0][1][1]) == {"'RL1'!M8", "'RL1'!N8"}
    assert not [a for a in e.operations.read("alice")["alerts"] if a["active"]]


def test_three_upload_retries_then_pause_like_gripper(environment, monkeypatch):
    e = environment

    def fail(identifier):
        with e.uploads.store.db() as db:
            row = db.execute("SELECT payload FROM uploads WHERE id=?", (identifier,)).fetchone()
            payload = json.loads(row["payload"])
            payload["error"] = "network_unavailable"
            db.execute(
                "UPDATE uploads SET status='failed',payload=? WHERE id=?",
                (json.dumps(payload), identifier),
            )

    monkeypatch.setattr(e.uploads, "_write", fail)
    e.service.configure("alice", IP, True)
    e.now[0] = 1030
    e.service.tick()
    identifier = finish_job(e)["id"]
    for retry in range(1, 4):
        advance(e, 61)
        finish_job(e)
        current = e.service.public()["tasks"][0]
        assert current["payload"]["upload_retries"] == retry
        with e.service.store.db() as db:
            scheduled = db.execute(
                "SELECT next_attempt FROM tasks WHERE id=?", (current["id"],)
            ).fetchone()[0]
        assert scheduled == e.now[0] + 60
    advance(e, 61)
    current = e.service.public()["tasks"][0]
    assert current["state"] == "paused"
    assert e.uploads.list("alice")[0]["id"] == identifier and len(e.uploads.list("alice")) == 1


def test_busy_device_and_end_paused_task_like_gripper(environment):
    e = environment
    remote, task = managed(e)
    with pytest.raises(ValueError, match="device_busy"):
        e.service.create("alice", "another-request", [e.machine], MODES[0], STAGES[0], 3)
    assert len(e.service.public()["tasks"]) == 1
    with pytest.raises(ValueError, match="only_paused"):
        e.service.end(task["id"])
    with e.service.store.db() as db:
        db.execute("UPDATE tasks SET state='paused' WHERE id=?", (task["id"],))
    e.service.end(task["id"])
    assert e.service.public()["tasks"][0]["state"] == "cancelled"
    assert not remote.commands


def running_status(e, remote, task, started_at):
    record = status_for(e, task)
    record['started_at'] = started_at
    put_status(remote, task, record)
    remote.files['/proc/321/stat'] = ('321 (python3) ' + ' '.join(['x'] * 19 + ['123'])).encode()
    remote.files['/proc/sys/kernel/random/boot_id'] = b'boot-1'
    return record


@pytest.mark.parametrize(('mode', 'phase', 'row', 'end'), [
    (MODES[0], STAGES[0], 8, '2026-12-15 09:36:00'),
    (MODES[1], STAGES[1], 11, '2026-12-14 03:07:12'),
    (MODES[0], STAGES[-1], 14, '2026-12-15 09:36:00'),
])
def test_verified_launch_records_current_stage_dates_once(environment, mode, phase, row, end):
    from datetime import datetime
    e = environment
    started = datetime.fromisoformat('2026-12-08T12:00:00+08:00').timestamp()
    e.now[0] = started - 100
    remote, task = managed(e, False, mode, phase)
    advance(e)
    advance(e)
    assert not e.writes  # Queuing or sending SSH alone does not confirm execution.
    running_status(e, remote, task, started)
    advance(e, 301)
    current = e.service.public()['tasks'][0]
    assert current['state'] == 'running' and current['payload']['run_dates_saved']
    assert e.writes[0][1][1] == {f"'RL1'!M{row}": '2026-12-08 12:00:00', f"'RL1'!N{row}": end}
    # Later polls and a scheduler restart must preserve the real start time.
    advance(e, 301)
    e.service = PmiAutomation(e.service.store.path, monitor=e.service.monitor, uploads=e.uploads,
                             clock=e.service.clock, client_factory=e.service.client_factory)
    advance(e)
    assert len(e.writes) == 1
    assert len([c for c in remote.commands if c.startswith('nohup')]) == 1


def test_date_failure_can_retry_without_restarting_hardware(environment, monkeypatch):
    e = environment
    remote, task = managed(e, False)
    advance(e)
    advance(e)
    running_status(e, remote, task, 1001)
    original = e.uploads.record_start_dates
    def fail(*_):
        raise ValueError('run_dates_missing')
    monkeypatch.setattr(e.uploads, 'record_start_dates', fail)
    advance(e)
    current = e.service.public()['tasks'][0]
    assert current['state'] == 'paused' and current['payload']['error'] == 'run_dates_missing'
    frozen = current['payload']['run_schedule']
    monkeypatch.setattr(e.uploads, 'record_start_dates', original)
    e.service.retry(task['id'])
    advance(e, 61)
    current = e.service.public()['tasks'][0]
    assert current['state'] == 'running' and current['payload']['run_dates_saved']
    assert current['payload']['run_schedule'] == frozen
    assert len([c for c in remote.commands if c.startswith('nohup')]) == 1


def test_runner_starting_state_does_not_write_dates(environment):
    e = environment
    remote, task = managed(e, False)
    advance(e)
    advance(e)
    record = running_status(e, remote, task, 1001)
    record['state'] = 'starting'
    put_status(remote, task, record)
    advance(e)
    assert e.service.public()['tasks'][0]['state'] == 'starting'
    assert not e.writes
