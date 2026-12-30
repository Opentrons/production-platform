from __future__ import annotations

import codecs
import shlex
from datetime import timedelta
from threading import Event
from types import SimpleNamespace
from unittest.mock import Mock

import mongomock
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from api.routers import test_management as routes
from modules.test_management.domain.execution.manager import (
    TestExecutionManager as ExecutionManager,
    build_remote_environment,
    build_remote_test_command,
)
from modules.test_management.domain.models.domain import (
    TestCase as DomainTestCase,
    TestCaseEdge as DomainTestCaseEdge,
    TestCaseNode as DomainTestCaseNode,
    TestExecutionInputRequest as ExecutionInputRequest,
    TestExecutionRunResponse as ExecutionRunResponse,
)
from modules.test_management.domain.repositories import TestCaseRepository as CaseRepository


def test_build_remote_test_command_sets_robot_working_directory() -> None:
    assert (
        build_remote_test_command(
            "python3 -m hardware_testing.scripts.jaw_lifetime",
            "/opt/opentrons-robot-server",
            "/data/production-testing",
            "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin",
        )
        == (
            "bash -lc 'mkdir -p /data/production-testing && cd /opt/opentrons-robot-server && export HOME=/data/production-testing XDG_CONFIG_HOME=/data/production-testing/.config PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin:$PATH && exec python3 -m hardware_testing.scripts.jaw_lifetime'"
        )
    )


def test_build_remote_test_command_quotes_paths() -> None:
    expected_shell = (
        "mkdir -p '/data/test home' && "
        "cd '/tmp/hardware testing' && "
        "export HOME='/data/test home' "
        "XDG_CONFIG_HOME='/data/test home/.config' "
        "PATH='/usr/bin:/opt/test tools/bin':$PATH && "
        "exec echo 'hello world'"
    )
    assert build_remote_test_command(
        "echo 'hello world'",
        "/tmp/hardware testing",
        "/data/test home",
        "/usr/bin:/opt/test tools/bin",
    ) == f"bash -lc {shlex.quote(expected_shell)}"


def test_build_remote_environment_sets_interactive_terminal_environment() -> None:
    assert build_remote_environment("/data/test home", "/usr/bin:/bin") == (
        "exec bash -l\n"
        "cd /opt/opentrons-robot-server\n"
        "export HOME='/data/test home'\n"
        "export XDG_CONFIG_HOME='/data/test home/.config'\n"
        "export PATH=/usr/bin:/bin:$PATH\n"
    )


@pytest.mark.parametrize(
    "command, working_directory, home_directory, path",
    [
        ("", "/tmp", "/data/test", "/bin"),
        ("echo ok", "", "/data/test", "/bin"),
        ("echo ok", "/tmp", "", "/bin"),
        ("echo ok", "/tmp", "/data/test", ""),
    ],
)
def test_build_remote_test_command_rejects_missing_values(
    command: str, working_directory: str, home_directory: str, path: str
) -> None:
    with pytest.raises(ValueError):
        build_remote_test_command(command, working_directory, home_directory, path)


def _make_flow_run() -> tuple[ExecutionManager, ExecutionRunResponse, str, str, str]:
    manager = ExecutionManager()
    start = DomainTestCaseNode(id="start", name="开始", kind="start")
    expect = DomainTestCaseNode(id="expect", name="等待脚本", kind="expect", expect="READY")
    end = DomainTestCaseNode(id="end", name="结束", kind="end")
    case = DomainTestCase(
        name="测试流程",
        product_id="product",
        product_name="产品",
        test_type="功能",
        command="echo READY",
        nodes=[start, expect, end],
        edges=[
            DomainTestCaseEdge(id="edge-start", source=start.id, target=expect.id),
            DomainTestCaseEdge(id="edge-expect", source=expect.id, target=end.id),
        ],
    )
    run = ExecutionRunResponse(
        id="run-test",
        case_id=case.id,
        case_name=case.name,
        command=case.command,
        status="running",
    )
    manager._runs[run.id] = run
    manager._plans[run.id] = manager._build_plan(case)
    return manager, run, start.id, expect.id, end.id


def test_reaching_end_node_waits_for_remote_process_exit() -> None:
    manager, run, start_id, _, end_id = _make_flow_run()
    manager._mark_node_running(run, start_id)

    manager._advance_flow_from_output(run.id, run, "READY")

    assert run.status == "running"
    assert run.current_node_id == end_id
    assert not any(event.type == "completed" for event in run.events)
    assert manager.history("")[0].current_node_name == "结束"


def test_submitting_input_to_end_node_keeps_run_active(monkeypatch: pytest.MonkeyPatch) -> None:
    manager, run, _, expect_id, end_id = _make_flow_run()
    expect = manager._plans[run.id].node_map[expect_id]
    expect.input_kind = "text"
    run.status = "waiting_input"
    run.current_node_id = expect_id
    run.waiting_node_id = expect_id
    run.waiting_input_kind = "text"
    monkeypatch.setattr(manager, "_write_to_ssh_stdin", lambda *_args: None)

    manager.submit_input(run.id, ExecutionInputRequest(node_id=expect_id, value="ok"))

    assert run.status == "running"
    assert run.current_node_id == end_id
    assert not any(event.type == "completed" for event in run.events)


def test_terminal_cursor_preserves_split_utf8_and_control_sequences() -> None:
    manager, run, *_ = _make_flow_run()
    run.mode = "xterm"
    manager.MAX_EVENTS_PER_RUN = 2
    decoder = codecs.getincrementaldecoder("utf-8")()
    channel = Mock()
    channel.recv_stderr_ready.return_value = False
    for chunk in [b"\x1b[32m\xe6", b"\xb5\x8b", b"\r\n"]:
        channel.recv_ready.side_effect = [True, False]
        channel.recv.return_value = chunk
        manager._read_available_output(run.id, channel, "", decoder)
    snapshot = manager.get_run(run.id)
    assert snapshot.event_offset == 1
    assert [event.message for event in snapshot.events] == ["测", "\r\n"]
    assert manager.get_run(run.id, after=2).events == snapshot.events[1:]
    assert manager.get_run(run.id, after=3).events == []


def test_read_output_reports_activity_for_idle_timeout() -> None:
    manager, run, *_ = _make_flow_run()
    run.mode = "xterm"
    decoder = codecs.getincrementaldecoder("utf-8")()
    channel = Mock()
    channel.recv_ready.side_effect = [True, False]
    channel.recv.return_value = b"still running\n"
    channel.recv_stderr_ready.return_value = False

    output_buffer, received_output = manager._read_available_output(run.id, channel, "", decoder)

    assert output_buffer == ""
    assert received_output is True

    channel.recv_ready.side_effect = None
    channel.recv_ready.return_value = False
    output_buffer, received_output = manager._read_available_output(run.id, channel, output_buffer, decoder)
    assert received_output is False


def test_history_pages_merge_live_and_saved_cases(monkeypatch: pytest.MonkeyPatch) -> None:
    repo = CaseRepository()
    db = mongomock.MongoClient().test_history
    monkeypatch.setattr(repo, "_database", lambda: db)
    manager = ExecutionManager(repo)
    _, live, *_ = _make_flow_run()
    manager._runs[live.id] = live
    for index in range(205):
        saved = live.model_copy(update={
            "id": f"saved-{index}", "case_id": f"case-{index}", "status": "passed",
            "created_at": live.created_at + timedelta(seconds=index),
        })
        repo.save_execution(saved)
        if index in {1, 200}:
            manager._runs[saved.id] = saved
    repo.save_execution(live.model_copy(update={"id": "private", "status": "passed", "owner_id": "other"}))
    ids = [
        item.id for offset in range(0, 206, 50)
        for item in manager.history("", offset=offset, limit=50)
    ]
    assert ids == [live.id] + [f"saved-{index}" for index in reversed(range(205))]


def test_history_filters_include_live_and_legacy_cases_before_pagination(monkeypatch: pytest.MonkeyPatch) -> None:
    repo = CaseRepository()
    db = mongomock.MongoClient().test_history
    monkeypatch.setattr(repo, "_database", lambda: db)
    manager = ExecutionManager(repo)
    monkeypatch.setattr(routes, "test_execution_manager", manager)
    _, live, *_ = _make_flow_run()
    live.product_name = "Flex"
    live.test_type = "QC"
    manager._runs[live.id] = live
    repo._collection().insert_one({"id": live.case_id, "product_name": "Flex", "test_type": "Calibration"})
    saved = live.model_copy(update={"id": "saved", "status": "passed", "product_name": "Flex Plus"})
    repo.save_execution(saved)
    repo.save_execution(saved.model_copy(update={"id": "private", "owner_id": "other", "product_name": "Hidden"}))
    for index in range(3):
        repo.save_execution(saved.model_copy(update={
            "id": f"old-{index}", "product_name": None, "test_type": None,
            "created_at": live.created_at - timedelta(seconds=index),
        }))
    db.test_execution_history.update_one({"_id": "old-0"}, {"$unset": {"product_name": "", "test_type": ""}})
    app = FastAPI()
    app.include_router(routes.router)
    app.dependency_overrides[routes.execution_user] = lambda: ""
    with TestClient(app) as browser:
        assert browser.get("/test-execution/history-filters").json() == [
            {"product_name": "Flex", "test_type": "Calibration"},
            {"product_name": "Flex", "test_type": "QC"},
            {"product_name": "Flex Plus", "test_type": "QC"},
        ]
        endpoint = "/test-execution/runs"
        assert [item["id"] for item in browser.get(endpoint, params={"test_type": "QC"}).json()] == [live.id, "saved"]
        assert [item["id"] for item in browser.get(endpoint, params={"product_name": "Flex"}).json()] == [
            live.id, "old-0", "old-1", "old-2",
        ]
        params = {"product_name": "Flex", "test_type": "Calibration", "status": "passed", "limit": 1}
        for index in range(3):
            page = browser.get(endpoint, params={**params, "offset": index}).json()
            assert [item["id"] for item in page] == [f"old-{index}"]
            assert page[0]["test_type"] == "Calibration"


def test_device_terminal_is_online_only_private_and_not_saved(monkeypatch: pytest.MonkeyPatch) -> None:
    repo = Mock()
    repo.list_executions.return_value = []
    repo.get_execution.return_value = None
    manager = ExecutionManager(repo)
    monkeypatch.setattr(routes, "test_execution_manager", manager)
    monkeypatch.setattr(routes.config, "use_simulated_device_scan", lambda: False)
    ip = "192.0.2.10"
    scan = Mock(return_value={"online_robots": [{"ip": ip, "online": True}]})
    monkeypatch.setattr(routes.robot_service, "load_robot_scan_cache", scan)
    ssh = Mock()
    channel = ssh.get_transport.return_value.open_session.return_value
    channel.recv_ready.side_effect = lambda: not channel.recv.called
    channel.recv.return_value = b"Robot ready"
    channel.recv_stderr_ready.return_value = False
    channel.exit_status_ready.return_value = False
    connect = Mock(return_value=ssh)
    monkeypatch.setattr(manager, "_connect_ssh", connect)
    app = FastAPI()
    app.include_router(routes.router)
    user = SimpleNamespace(id="owner", role="operator")
    auth = Mock()
    auth.store.get_role_permissions.return_value = {
        "operator": ["product_line_tests"], "engineer": ["product_line_tests"]
    }
    app.dependency_overrides[routes.require_platform_access] = lambda: user
    app.dependency_overrides[routes.get_auth_service] = lambda: auth
    url = f"/robots/{ip}/control/terminal"
    size = {"cols": 90, "rows": 24, "scan_port": 32000}
    with TestClient(app) as browser:
        assert browser.post(url, json=size).status_code == 403
        user.role = "engineer"
        assert browser.post("/robots/192.0.2.11/control/terminal", json=size).status_code == 400
        connect.assert_not_called()
        response = browser.post(url, json=size)
        assert response.status_code == 200
        scan.assert_called_with(32000)
        run_id = response.json()["id"]
        path = f"/test-execution/runs/{run_id}"
        try:
            snapshot = browser.get(path, params={"after": 4}).json()
            assert snapshot["terminal_ready"] and snapshot["events"][-1]["message"] == "Robot ready"
            worker = manager._sessions[run_id].worker
            connect.assert_called_once_with(ip, key_only=True)
            channel.invoke_shell.assert_called_once()
            channel.exec_command.assert_not_called()
            assert browser.get("/test-execution/runs").json() == []
            assert browser.post(url, json=size).status_code == 409
            assert browser.post(path + "/terminal", json={"data": "date\r"}).status_code == 204
            channel.sendall.assert_any_call(b"date\r")
            user.id = "other"
            assert browser.post(path + "/terminal", json={"data": "x"}).status_code == 404
            user.id = "owner"
            user.role = "operator"
            assert browser.get(path).status_code == 403
            user.role = "engineer"
            assert browser.post(path + "/stop").status_code == 200
        finally:
            manager.stop_run(run_id)
        worker.join(2)
        assert not worker.is_alive()
        assert run_id not in manager._terminal_contacts
        assert channel.close.called
        repo.save_execution.assert_not_called()


def test_disconnected_device_terminal_expires(monkeypatch: pytest.MonkeyPatch) -> None:
    manager = ExecutionManager()
    connected = Event()
    release = Event()
    ssh = Mock()
    channel = ssh.get_transport.return_value.open_session.return_value
    channel.invoke_shell.side_effect = lambda: (connected.set(), release.wait(2))
    monkeypatch.setattr(manager, "_connect_ssh", Mock(return_value=ssh))
    monkeypatch.setattr(manager, "TERMINAL_DISCONNECT_SECONDS", 0)
    run = manager.open_device_terminal("192.0.2.10", routes.TerminalSize(cols=80, rows=20), "owner")
    assert connected.wait(2)
    worker = manager._sessions[run.id].worker
    release.set()
    worker.join(2)
    assert manager.get_run(run.id).status == "timeout"
    assert run.id not in manager._sessions
    assert channel.close.called


def test_xterm_detach_resume_and_saved_history(monkeypatch: pytest.MonkeyPatch) -> None:
    repo = CaseRepository()
    db = mongomock.MongoClient().test_history
    monkeypatch.setattr(repo, "_database", lambda: db)
    manager = ExecutionManager(repo)
    monkeypatch.setattr(routes, "test_execution_manager", manager)
    case = DomainTestCase(name="Interactive", product_id="test", product_name="Robot", test_type="QC", command="test")
    monkeypatch.setattr(routes.test_case_service, "get_case", lambda case_id: case)
    ip = "192.0.2.10"
    monkeypatch.setattr(routes.robot_service, "load_robot_scan_cache", lambda: {"online_robots": [{"ip": ip}]})
    client = Mock()
    channel = client.get_transport.return_value.open_session.return_value
    channel.recv_ready.side_effect = lambda: not channel.recv.called
    channel.recv.return_value = b"\x1b[32mREADY\r\n"
    channel.recv_stderr_ready.return_value = False
    finished = Event()
    channel.exit_status_ready.side_effect = finished.is_set
    channel.recv_exit_status.return_value = 0
    monkeypatch.setattr(manager, "_connect_ssh", Mock(return_value=client))
    app = FastAPI()
    app.include_router(routes.router)
    app.dependency_overrides[routes.execution_user] = lambda: "owner"
    endpoint = "/test-execution/runs"
    payload = {"case_id": case.id, "device_ip": ip, "mode": "xterm", "cols": 132}
    with TestClient(app) as browser:
        assert browser.post(endpoint, json={**payload, "device_ip": "192.0.2.11"}).status_code == 400
        started = browser.post(endpoint, json=payload)
        assert started.status_code == 200
        run_id = started.json()["id"]
        path = f"{endpoint}/{run_id}"
        assert browser.post(endpoint, json=payload).status_code == 429
    try:
        with TestClient(app) as browser:
            summary = browser.get(endpoint).json()[0]
            assert summary["id"] == run_id and "events" not in summary and "owner_id" not in summary
            run = browser.get(path).json()
            if not any(event["type"] == "ssh_output" for event in run["events"]):
                run = browser.get(path, params={"after": 4}).json()
            assert run["terminal_ready"]
            assert run["events"][-1]["message"] == "\x1b[32mREADY\r\n"
            channel.get_pty.assert_called_once_with(term="xterm-256color", width=132, height=30)
            channel.exec_command.assert_called_once()
            worker = manager._sessions[run_id].worker
            assert browser.post(path + "/terminal", json={"cols": 90, "rows": 25}).status_code == 204
            channel.resize_pty.assert_called_once_with(width=90, height=25)
            assert browser.post(path + "/terminal", json={"data": "\x1b[A\r"}).status_code == 204
            channel.sendall.assert_called_once_with(b"\x1b[A\r")
            assert browser.post(path + "/complete", json={"status": "passed"}).status_code == 409
            app.dependency_overrides[routes.execution_user] = lambda: "other"
            assert browser.get(endpoint).json() == []
            assert browser.get(path).status_code == 404
            assert browser.post(path + "/terminal", json={"data": "test"}).status_code == 404
            assert browser.post(path + "/stop").status_code == 404
    finally:
        finished.set()
    worker.join(2)
    assert manager.get_run(run_id).status == "passed"
    assert not manager.get_run(run_id).terminal_ready
    monkeypatch.setattr(routes, "test_execution_manager", ExecutionManager(repo))
    with TestClient(app) as browser:
        assert browser.get(path).status_code == 404
        app.dependency_overrides[routes.execution_user] = lambda: "owner"
        assert browser.get(endpoint).json()[0]["status"] == "passed"
        replay = browser.get(path).json()
        assert any(event["message"] == "\x1b[32mREADY\r\n" for event in replay["events"])
        assert browser.post(path + "/terminal", json={"data": "test"}).status_code == 404
