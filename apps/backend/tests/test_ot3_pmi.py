from __future__ import annotations

import io
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from modules.aging_validation.dashboard_cache import DashboardCache
from modules.ot3_pmi.reports import MODES, STAGES, PmiReports, parse_report, raw_trend
from modules.ot3_pmi.monitor import PmiReader, PmiStore, parse_log
from modules.aging_workspace.sampling import SAMPLE_TTL

SID = "1m4gayVGNkgkgxr_zf_SZHt575BXAuNctoatiJiBzvRE"


def report_rows(name="RL1", populated=True):
    rows = [[] for _ in range(6)]
    rows.append(
        [
            "Status",
            "Lifetime",
            "SN",
            "Mode",
            "Total Cycles",
            "Test Duration (min)",
            "Hours",
            "Days",
            "Avg Diff X (mm)",
            "Avg Diff Y (mm)",
            "Avg Diff Z (mm)",
            "Total Stalls",
            "Start Date",
            "End Date",
            "源数据链接 / Source Link",
            "数据源工作表 / Data Source Sheet",
        ]
    )
    for stage in STAGES:
        for mode in MODES:
            source = f"{stage.split()[0]}-{name}-{mode}"
            is_first = len(rows) == 7 and populated
            row = [
                "Completed" if is_first else "Pending",
                stage,
                name if is_first else "",
                mode if is_first else "",
                12500 if is_first else 0,
                "",
                165.55 if is_first else "",
                "",
                -0.018403 if is_first else "",
                0.029820 if is_first else "",
                -0.000190 if is_first else "",
                0 if is_first else "",
                "",
                "",
                source,
                source,
            ]
            rows.append(row)
    rows.extend([[], [], []])
    rows.append(
        [
            "SN",
            "Lifetime",
            "Mode",
            "Diff X Mean (mm)",
            "Diff X Max |Err| (mm)",
            "Diff X StdDev (mm)",
            "Diff Y Mean (mm)",
            "Diff Y Max |Err| (mm)",
            "Diff Y StdDev (mm)",
            "Diff Z Mean (mm)",
            "Diff Z Max |Err| (mm)",
            "Diff Z StdDev (mm)",
            "Total Stalls",
            "XY 阈值 (mm)",
            "Z 阈值 (mm)",
            "综合判定 / Result",
            "数据源工作表 / Data Source Sheet",
        ]
    )
    for i in range(8):
        first = i == 0 and populated
        rows.append(
            [
                name if first else "",
                rows[7 + i][1],
                rows[7 + i][3],
                "",
                0.025122 if first else "",
                "",
                "",
                0.032042 if first else "",
                "",
                "",
                0.002 if first else "",
                "",
                0 if first else "",
                0.05,
                0.01,
                "PASS" if first else "",
                rows[7 + i][15],
            ]
        )
    return rows


def metadata():
    sheets = [
        {"title": "设备测试汇总", "sheetId": 1000},
        {"title": "RL1", "sheetId": 1001},
        {"title": "RL2", "sheetId": 1002},
        {"title": "Template", "sheetId": 2001},
    ]
    for device in ("RL1", "RL2"):
        for stage in STAGES:
            for mode in MODES:
                sheets.append(
                    {"title": f"{stage.split()[0]}-{device}-{mode}", "sheetId": 3000 + len(sheets)}
                )
    return sheets


def test_dual_mode_reports_include_empty_devices_and_preserve_missing_measurements():
    sheets = {s["title"]: s for s in metadata()}
    ready = parse_report(sheets["RL1"], report_rows(), SID, sheets)
    empty = parse_report(sheets["RL2"], report_rows("RL2", False), SID, sheets)
    assert len(ready["runs"]) == len(empty["runs"]) == 8
    assert ready["percent"] == 12.5
    assert ready["cycles"] == 12500
    assert ready["hours"] == 165.55
    assert ready["precision"] == "PASS"
    assert ready["measured_tasks"] == 1
    assert empty["percent"] == 0
    assert empty["precision"] is None
    assert empty["runs"][0]["mean"] == [None, None, None]
    assert empty["runs"][0]["max_abs"] == [None, None, None]
    assert [r["mode"] for r in empty["runs"]] == list(MODES) * 4
    assert not ready["warnings"] and not empty["warnings"]


def test_report_totals_only_include_completed_tasks_and_detect_bad_sources():
    sheets = {s["title"]: s for s in metadata()}
    rows = report_rows()
    rows[8][0] = "In Progress"
    rows[8][4] = 6000
    rows[8][6] = 80
    rows[8][15] = "1/2-RL2-high_throughput_1000"
    parsed = parse_report(sheets["RL1"], rows, SID, sheets)
    assert parsed["cycles"] == 12500 and parsed["hours"] == 165.55
    assert parsed["current_mode"] == MODES[1]
    assert parsed["status"] == "running"
    assert any("source_device_mismatch" in w for w in parsed["warnings"])
    assert any("source_stage_mismatch" in w for w in parsed["warnings"])


class Driver:
    def __init__(self):
        self.calls = 0
        self.fail = False

    def get_file_metadata(self, _):
        self.calls += 1
        if self.fail:
            raise RuntimeError("disconnected")
        return SimpleNamespace(name="OT3 report", modified_time=None)

    def get_sheet_metadata(self, _):
        return metadata()

    def _quote_sheet_title(self, title):
        return f"'{title}'"

    def read_spreadsheet_ranges(self, _, ranges):
        results = []
        for r in ranges:
            if "设备测试汇总" in r:
                results.append(
                    [
                        ["设备工作表 / Device Sheet", "报告链接 / Report Link"],
                        ["RL1"],
                        ["RL2"],
                        [],
                        ["各阶段测试状态矩阵"],
                    ]
                )
            else:
                name = r.split("'")[1]
                results.append(report_rows(name, name == "RL1"))
        return results


def test_dashboard_discovery_cache_isolation_and_fallback(tmp_path):
    driver = Driver()
    service = PmiReports(driver, DashboardCache(tmp_path / "pmi.sqlite3"))
    report = service.load(SID)
    assert [d["name"] for d in report["devices"]] == ["RL1", "RL2"]
    assert report["summary"]["completed_tasks"] == 1
    assert report["summary"]["total_tasks"] == 16
    service.load(SID)
    assert driver.calls == 1
    driver.fail = True
    stale = service.load(SID, True)
    assert stale["stale"] and stale["cached"] and stale["devices"] == report["devices"]
    other_cache = DashboardCache(tmp_path / "gripper.sqlite3")
    assert other_cache.read(SID) is None


def test_consolidated_report_syncs_all_eight_devices_and_precision(tmp_path):
    def consolidated_rows(name):
        old = report_rows(name, name == "RL1")
        headers = old[6][:14] + [
            "Diff X Max |Err| (mm)", "Diff X StdDev (mm)",
            "Diff Y Max |Err| (mm)", "Diff Y StdDev (mm)",
            "Diff Z Max |Err| (mm)", "Diff Z StdDev (mm)",
            "XY 阈值 (mm)", "Z 阈值 (mm)", "综合判定 / Result",
            "源数据链接 / Source Link", "数据源工作表 / Data Source Sheet",
        ]
        rows = old[:6] + [headers]
        for i, row in enumerate(old[7:15]):
            precision = [0.025, 0.001, 0.032, 0.003, 0.002, 0.0004, 0.5, 0.5,
                         "PASS" if name == "RL1" and i == 0 else ""]
            rows.append(row[:14] + precision + row[14:16])
        return rows

    class ExpandedDriver(Driver):
        def get_sheet_metadata(self, _):
            return ([{"title": "设备测试汇总", "sheetId": 1000}] +
                    [{"title": f"RL{i}", "sheetId": 1000 + i} for i in range(1, 9)] +
                    [{"title": f"{stage.split()[0]}-RL{i}-{mode}", "sheetId": 3000 + i}
                     for i in range(1, 9) for stage in STAGES for mode in MODES])

        def read_spreadsheet_ranges(self, _, ranges):
            results = []
            for r in ranges:
                if "设备测试汇总" in r:
                    results.append([["设备工作表 / Device Sheet", "报告链接 / Report Link"]] +
                                   [[f"RL{i}"] for i in range(1, 9)] +
                                   [["各阶段测试状态矩阵"]])
                else:
                    # Model the real API truncating fields outside the request.
                    width = 25 if r.endswith("Y200") else 17
                    results.append([row[:width] for row in consolidated_rows(r.split("'")[1])])
            return results

    service = PmiReports(ExpandedDriver(), DashboardCache(tmp_path / "expanded.sqlite3"))
    report = service.load(SID, True)
    assert [d["name"] for d in report["devices"]] == [f"RL{i}" for i in range(1, 9)]
    assert report["summary"]["total_tasks"] == 64
    run = report["devices"][0]["runs"][0]
    assert run["source_sheet"] == "1/4-RL1-low_throughput"
    assert run["precision"] == "PASS"
    assert run["max_abs"] == [0.025, 0.032, 0.002]
    assert run["stddev"] == [0.001, 0.003, 0.0004]
    assert run["xy_threshold"] == run["z_threshold"] == 0.5
    assert not report["warnings"]


def test_raw_trend_preserves_actual_zeros_empty_modes_and_full_sampling_range():
    rows = [
        ["Robot Name", "RL1"],
        ["Cycle", "Difference X (mm)", "Difference Y (mm)", "Difference Z (mm)"],
    ]
    rows += [[i, i, 0, ""] for i in range(1, 6)]
    trend = raw_trend(MODES[0], rows)
    assert [p["cycle"] for p in trend["points"]] == [1, 2, 3, 4, 5]
    assert trend["points"][0]["values"] == [1, 0, None]
    assert [s["values"][0] for s in trend["segments"]] == [1, 2, 3, 4, 5]
    assert raw_trend(MODES[1], []) == dict(mode=MODES[1], count=0, points=[], segments=[])
    rows += [[i, i, 0, ""] for i in range(6, 501)]
    trend = raw_trend(MODES[0], rows)
    assert len(trend["points"]) == 100
    assert trend["points"][0]["cycle"] == 1 and trend["points"][-1]["cycle"] == 500
    assert trend["segments"][0]["values"][0] == 50.5


def test_log_parser_partial_lines_restart_and_final_cycle_semantics():
    state = parse_log({}, b"test_config: high_throughput_1000\n========== Cycle 64")
    assert "current_cycle" not in state
    parse_log(state, b"51/12500 ==========\n")
    assert state["current_cycle"] == 6451
    assert state["log_mode"] == MODES[1]
    parse_log(state, b"========== Cycle 12500/12500 ==========\n")
    assert not state.get("completed")
    parse_log(state, b"Traceback (most recent call last):\n")
    assert state["fatal"]
    parse_log(state, b"========== Cycle 1/12500 ==========\n")
    assert state["current_cycle"] == 1 and not state["fatal"]
    parse_log(state, b"Test Completed\n")
    assert state["completed"]


class RemoteFile(io.BytesIO):
    def stat(self):
        return SimpleNamespace(st_size=len(self.getvalue()))


class FakeSftp:
    def __init__(self, data):
        self.data = data

    def open(self, *_):
        return RemoteFile(self.data)


def probe(process=True, phase="1_4", file_id="1:2"):
    return dict(
        file_id=file_id,
        mtime=1000,
        processes=(
            [dict(id="boot:1:2", target="12500", phase=phase, stdout_id=file_id)] if process else []
        ),
    )


def test_incremental_reader_rotation_copytruncate_process_and_log_consistency():
    reader = PmiReader("192.168.6.244")
    sftp = FakeSftp(b"test_config: low_throughput\n========== Cycle 6/12500 ==========\n")
    state = reader.read_channel(sftp, MODES[0], {}, probe(), 1000)
    assert state["phase"] == STAGES[0] and state["current_cycle"] == 6
    session = state["session_id"]
    sftp.data += b"========== Cycle 8/12500 ==========\n"
    state = reader.read_channel(sftp, MODES[0], state, probe(), 1030)
    assert state["current_cycle"] == 8 and state["session_id"] == session
    assert len(state["history"]) == 2
    state = reader.read_channel(sftp, MODES[0], state, probe(file_id="1:3"), 1060)
    assert state["session_id"] != session
    session = state["session_id"]
    sftp.data = b"test_config: low_throughput\n========== Cycle 1/12500 ==========\n"
    state = reader.read_channel(sftp, MODES[0], state, probe(file_id="1:3"), 1090)
    assert state["current_cycle"] == 1 and state["session_id"] != session
    wrong = probe(file_id="1:3")
    wrong["processes"][0]["stdout_id"] = "wrong-file"
    assert reader.read_channel(sftp, MODES[0], state, wrong, 1120)["conflict"] == "log_not_current"
    wrong = probe(file_id="1:3")
    wrong["processes"][0]["target"] = "2000"
    assert (
        reader.read_channel(sftp, MODES[0], state, wrong, 1150)["conflict"]
        == "process_target_mismatch"
    )


def test_monitor_persistence_freshness_duplicate_links_and_eta(tmp_path):
    clock = [1000]
    store = PmiStore(tmp_path / "pmi.sqlite3", clock=lambda: clock[0])
    store.configure_machine("192.168.6.244", "RL1", True, "RL1", SID)
    assert store.claim("192.168.6.244", "worker")
    state = dict(
        sampled_at=1000,
        channels={
            MODES[1]: dict(
                process_running=True,
                current_cycle=100,
                target_cycles=12500,
                updated_at=1000,
                history=[dict(at=970, cycle=98), dict(at=1000, cycle=100)],
            )
        },
    )
    assert store.save("192.168.6.244", "worker", state)
    channel = store.public()["devices"][0]["channels"][1]
    assert channel["status"] == "running" and channel["remaining_seconds"] > 0
    clock[0] = 1000 + SAMPLE_TTL + 1
    assert store.public()["devices"][0]["channels"][1]["status"] == "offline"
    clock[0] = 1000
    store.configure_machine("192.168.6.245", "other", True, "RL1", SID)
    assert all(d["association_conflict"] for d in store.public()["devices"])
    store.configure_machine("192.168.6.245", "other", False, "RL1", SID)
    assert not store.public()["devices"][0]["association_conflict"]
    restored = PmiStore(tmp_path / "pmi.sqlite3", clock=lambda: 1000)
    assert len(restored.rows()) == 2
    assert restored.public()["devices"][0]["channels"][1]["current_cycle"] == 100
    store.remove("192.168.6.245")
    assert len(store.rows()) == 1
    with pytest.raises(ValueError):
        store.configure_machine("127.0.0.1", "bad", True, "RL1", SID)


def test_pmi_api_validation_and_source_parameters(monkeypatch, tmp_path):
    from api.routers import ot3_pmi

    service = PmiReports(Driver(), DashboardCache(tmp_path / "report.sqlite3"))
    monkeypatch.setattr(ot3_pmi, "pmi_reports", lambda: service)
    app = FastAPI()
    app.include_router(ot3_pmi.router)
    client = TestClient(app)
    response = client.get("/production/aging-validation/ot3-pmi/dashboard", params={"source": SID})
    assert response.status_code == 200
    assert response.json()["summary"]["devices"] == 2
    response = client.get(
        "/production/aging-validation/ot3-pmi/dashboard",
        params={"source": "https://example.com/spreadsheets/d/not-google"},
    )
    assert response.status_code == 422
    response = client.get(
        "/production/aging-validation/ot3-pmi/trend",
        params={"source": SID, "sheet_id": 1001, "stage": "bad stage"},
    )
    assert response.status_code == 422


def test_manual_stage_binding_expires_with_log_session(tmp_path):
    store = PmiStore(tmp_path / "pmi.sqlite3", clock=lambda: 1000)
    store.configure_machine("192.168.6.244", "RL1", True, "RL1", SID)
    store.claim("192.168.6.244", "worker")
    state = dict(
        sampled_at=1000,
        channels={MODES[0]: dict(session_id="batch-1", current_cycle=12500, target_cycles=12500)},
    )
    store.save("192.168.6.244", "worker", state)
    store.bind_stage("192.168.6.244", MODES[0], "batch-1", STAGES[0])
    assert store.public()["devices"][0]["channels"][0]["phase"] == STAGES[0]
    state["channels"][MODES[0]]["session_id"] = "batch-2"
    store.save("192.168.6.244", "worker", state)
    assert store.public()["devices"][0]["channels"][0]["phase"] is None
    with pytest.raises(ValueError, match="session_changed"):
        store.bind_stage("192.168.6.244", MODES[0], "batch-1", STAGES[0])
    state["channels"][MODES[0]]["phase"] = STAGES[1]
    store.save("192.168.6.244", "worker", state)
    with pytest.raises(ValueError, match="process_stage_mismatch"):
        store.bind_stage("192.168.6.244", MODES[0], "batch-2", STAGES[0])


@pytest.mark.parametrize(('mode', 'days'), [(MODES[0], 6.9), (MODES[1], 5.63)])
def test_monitor_eta_uses_fixed_duration_when_speed_samples_are_insufficient(tmp_path, mode, days):
    now = [1_800_000_000]
    started = now[0] - 86400
    store = PmiStore(tmp_path / 'fixed-eta.sqlite3', clock=lambda: now[0])
    store.configure_machine('192.168.6.244', 'RL1', True, 'RL1', SID)
    assert store.claim('192.168.6.244', 'worker')
    state = dict(sampled_at=now[0], channels={mode: dict(
        started_at=started, process_running=True, current_cycle=6251, target_cycles=12500,
        updated_at=now[0], history=[dict(at=now[0], cycle=6251)])})
    assert store.save('192.168.6.244', 'worker', state)
    channel = next(c for c in store.public()['devices'][0]['channels'] if c['mode'] == mode)
    assert channel['started_at'] == started
    assert channel['estimate_source'] == 'fixed'
    assert channel['estimated_end'] == pytest.approx(started + days * 86400)
    remaining = channel['remaining_seconds']
    now[0] += 30
    later = next(c for c in store.public()['devices'][0]['channels'] if c['mode'] == mode)
    assert later['estimated_end'] == channel['estimated_end']
    assert later['remaining_seconds'] == pytest.approx(remaining - 30)
    # Estimate also works before accumulating speed samples.
    state['channels'][mode]['history'] = []
    assert store.save('192.168.6.244', 'worker', state)
    assert next(c for c in store.public()['devices'][0]['channels'] if c['mode'] == mode)['estimated_end'] == channel['estimated_end']


@pytest.mark.parametrize('mode', MODES)
def test_monitor_eta_prefers_recent_speed_and_keeps_observation_anchor(tmp_path, mode):
    now = [1_800_000_000]
    store = PmiStore(tmp_path / 'observed-eta.sqlite3', clock=lambda: now[0])
    store.configure_machine('192.168.6.244', 'RL1', True, 'RL1', SID)
    store.claim('192.168.6.244', 'worker')
    channel = dict(started_at=now[0]-86400, process_running=True, current_cycle=101,
                   target_cycles=201, updated_at=now[0], history=[
                       dict(at=now[0]-3600, cycle=61), dict(at=now[0]-1800, cycle=71),
                       dict(at=now[0]-900, cycle=86), dict(at=now[0], cycle=101)])
    state = dict(sampled_at=now[0], channels={mode: channel})
    store.save('192.168.6.244', 'worker', state)
    first = next(c for c in store.public()['devices'][0]['channels'] if c['mode'] == mode)
    # The recent 30 cycles took 30 minutes; the cycle just started is unfinished.
    assert first['estimate_source'] == 'observed'
    assert first['estimated_end'] == now[0] + 101 * 60
    assert first['remaining_seconds'] == 101 * 60
    now[0] += 30
    later = next(c for c in store.public()['devices'][0]['channels'] if c['mode'] == mode)
    assert later['estimated_end'] == first['estimated_end'], 'An unchanged history must not shift the window on refresh'
    assert later['remaining_seconds'] == first['remaining_seconds'] - 30
    now[0] += 1170
    state['sampled_at'] = channel['updated_at'] = now[0]
    channel['current_cycle'] = 111
    channel['history'].append(dict(at=now[0], cycle=111))
    store.save('192.168.6.244', 'worker', state)
    slower = next(c for c in store.public()['devices'][0]['channels'] if c['mode'] == mode)
    assert slower['estimate_source'] == 'observed'
    assert slower['estimated_end'] == now[0] + 91 * 120


def test_speed_estimate_rejects_invalid_or_short_samples_and_counts_last_cycle():
    from modules.ot3_pmi.estimate import estimate_end
    state = dict(current_cycle=10, target_cycles=10, started_at=100, updated_at=1000)
    invalid_histories = [[], [dict(at=1000, cycle=10)],
                         [dict(at=980, cycle=9), dict(at=1000, cycle=10)],
                         [dict(at=900, cycle=10), dict(at=1000, cycle=9)],
                         [dict(at=900, cycle=8), dict(at=1000, cycle=9)],
                         [dict(at=900, cycle=8), dict(at=1100, cycle=10)],
                         [dict(at=900, cycle=8), dict(at=float('nan'), cycle=10)]]
    for history in invalid_histories:
        assert estimate_end({**state, 'history': history}, MODES[0], 1000) == (100 + 596160, 'fixed')
    assert estimate_end({**state, 'history': [dict(at=900, cycle=8), dict(at=1000, cycle=10)]}, MODES[0], 1000) == (1050, 'observed')


@pytest.mark.parametrize(('mode', 'duration'), [(MODES[0], 596160), (MODES[1], 486432)])
def test_monitor_eta_without_start_uses_remaining_cycle_fraction(tmp_path, mode, duration):
    now = [1_800_000_000]
    store = PmiStore(tmp_path / 'legacy-eta.sqlite3', clock=lambda: now[0])
    store.configure_machine('192.168.6.244', 'RL1', True, 'RL1', SID)
    store.claim('192.168.6.244', 'worker')
    store.save('192.168.6.244', 'worker', dict(sampled_at=now[0], channels={mode: dict(
        process_running=True, current_cycle=6251, target_cycles=12500,
        updated_at=now[0], history=[])}))
    channel = next(c for c in store.public()['devices'][0]['channels'] if c['mode'] == mode)
    assert channel['estimated_end'] == now[0] + duration / 2
    assert channel['remaining_seconds'] == duration / 2
    now[0] += 30
    later = next(c for c in store.public()['devices'][0]['channels'] if c['mode'] == mode)
    assert later['estimated_end'] == channel['estimated_end']


@pytest.mark.parametrize('mode', MODES)
@pytest.mark.parametrize('observed', [True, False])
def test_offline_ot3_retains_last_speed_or_plan_estimate(tmp_path, mode, observed):
    now = [1_800_000_000]
    store = PmiStore(tmp_path / 'offline.sqlite3', clock=lambda: now[0])
    store.configure_machine('192.168.6.244', 'RL1', True, 'RL1', SID)
    store.claim('192.168.6.244', 'worker')
    state = dict(process_running=True, current_cycle=100, target_cycles=200,
                 updated_at=now[0], started_at=now[0]-10000,
                 history=[dict(at=now[0]-60, cycle=99), dict(at=now[0], cycle=100)] if observed else [])
    snapshot = dict(sampled_at=now[0], channels={mode: state})
    store.save('192.168.6.244', 'worker', snapshot)
    first = next(c for c in store.public()['devices'][0]['channels'] if c['mode'] == mode)
    now[0] += 3600
    offline = next(c for c in store.public()['devices'][0]['channels'] if c['mode'] == mode)
    assert offline['status'] == 'offline'
    assert offline['estimated_end'] == first['estimated_end']
    assert offline['estimate_source'] == ('observed' if observed else 'fixed')
    for change in [dict(completed=True), dict(fatal=True), dict(conflict='log_not_current')]:
        store.save('192.168.6.244', 'worker', {**snapshot, 'channels': {mode: {**state, **change}}})
        channel = next(c for c in store.public()['devices'][0]['channels'] if c['mode'] == mode)
        assert channel['estimated_end'] is None


def test_offline_legacy_ot3_final_cycle_can_be_projected_without_running_process(tmp_path):
    now = [1_800_000_000]
    store = PmiStore(tmp_path / 'offline-final.sqlite3', clock=lambda: now[0])
    store.configure_machine('192.168.6.244', 'RL1', True, 'RL1', SID)
    store.claim('192.168.6.244', 'worker')
    updated = now[0]-86400
    state = dict(process_running=False, current_cycle=12500, target_cycles=12500,
                 updated_at=updated, history=[], completed=False)
    store.save('192.168.6.244', 'worker', dict(sampled_at=updated, channels={MODES[0]: state}))
    result = store.public()['devices'][0]['channels'][0]
    assert result['status'] == 'offline' and result['finished_at'] is None
    assert result['estimate_source'] == 'progress'
    assert result['estimated_end'] == pytest.approx(updated + 596160/12500)
    now[0] += 3600
    assert store.public()['devices'][0]['channels'][0]['estimated_end'] == result['estimated_end']


def test_reader_records_actual_process_start_and_resets_for_new_run():
    reader = PmiReader('192.168.6.244')
    sftp = FakeSftp(b'test_config: low_throughput\n========== Cycle 6/12500 ==========\n')
    first = probe()
    first['processes'][0]['started_at'] = 900
    state = reader.read_channel(sftp, MODES[0], {}, first, 1000)
    assert state['started_at'] == 900
    second = probe()
    second['processes'][0].update(id='boot:2:3', started_at=1100)
    state = reader.read_channel(sftp, MODES[0], state, second, 1200)
    assert state['started_at'] == 1100


def test_managed_log_keeps_start_time_and_restart_clears_it():
    record = dict(schema_version=1, test_type='ot3_pmi', mode=MODES[0], phase=STAGES[0],
                  run_id='managed-run', completed_cycles=0, target_cycles=12500,
                  state='running', started_at=900)
    state = parse_log({}, ('Gantry Run: ' + json.dumps(record) + '\n========== Cycle 6/12500 ==========\n').encode())
    assert state['started_at'] == 900
    parse_log(state, b'========== Cycle 1/12500 ==========\n')
    assert state['started_at'] is None


@pytest.mark.parametrize('mode', MODES)
def test_pmi_completion_record_persists_and_is_cleared_for_new_run(tmp_path, mode):
    result = dict(schema_version=1, test_type='ot3_pmi', mode=mode, phase=STAGES[0],
                  run_id='completed-run', completed_cycles=12500, target_cycles=12500,
                  state='success', exit_code=0, started_at=800, finished_at=990)
    data = ('Gantry Result: ' + json.dumps(result) + '\nTest Completed!\n').encode()
    reader = PmiReader('192.168.6.244')
    sftp = FakeSftp(data)
    state = reader.read_channel(sftp, mode, {}, probe(process=False), 1000)
    assert state['finished_at'] == 990 and state['completion_time_source'] == 'result'
    state = reader.read_channel(sftp, mode, state, {**probe(process=False), 'mtime': 1030}, 1060)
    assert state['finished_at'] == 990
    store = PmiStore(tmp_path / 'completion.sqlite3', clock=lambda: 1060)
    store.configure_machine('192.168.6.244', 'RL1', True, 'RL1', SID)
    store.claim('192.168.6.244', 'test')
    store.save('192.168.6.244', 'test', dict(sampled_at=1060, channels={mode: state}))
    restored = PmiStore(store.path, clock=lambda: 1060)
    channel = next(c for c in restored.public()['devices'][0]['channels'] if c['mode'] == mode)
    assert channel['status'] == 'finished' and channel['finished_at'] == 990
    parse_log(state, b'========== Cycle 1/12500 ==========\n')
    assert state['finished_at'] is None and not state['completed']
    failed = {**result, 'run_id': 'failed-run', 'state': 'failed', 'exit_code': 1}
    parse_log(state, ('Gantry Result: ' + json.dumps(failed) + '\n').encode())
    assert state['finished_at'] is None


def test_pmi_legacy_completed_log_backfills_time_and_existing_snapshot():
    reader = PmiReader('192.168.6.244')
    sftp = FakeSftp(b'========== Cycle 12500/12500 ==========\nTest Completed!\n')
    state = reader.read_channel(sftp, MODES[0], {}, probe(process=False), 1500)
    assert state['finished_at'] == 1000 and state['completion_time_source'] == 'log'
    state.pop('finished_at')
    state.pop('completion_time_source')
    state = reader.read_channel(sftp, MODES[0], state, probe(process=False), 1600)
    assert state['finished_at'] == 1000, 'Backfill works without new bytes after upgrading'


def test_overdue_fixed_duration_estimate_clamps_remaining_to_zero(tmp_path):
    now = 1_800_000_000
    store = PmiStore(tmp_path / 'overdue.sqlite3', clock=lambda: now)
    store.configure_machine('192.168.6.244', 'RL1', True, 'RL1', SID)
    store.claim('192.168.6.244', 'worker')
    store.save('192.168.6.244', 'worker', dict(sampled_at=now, channels={MODES[0]: dict(
        started_at=now-7*86400, process_running=True, current_cycle=12000,
        target_cycles=12500, updated_at=now, history=[])}))
    channel = store.public()['devices'][0]['channels'][0]
    assert channel['status'] == 'running'
    assert channel['estimated_end'] < now and channel['remaining_seconds'] == 0


def test_process_probe_derives_start_time_from_boot_and_process_ticks(capsys):
    import builtins
    from modules.ot3_pmi.monitor import PROBE
    log = '/data/logs/gantry_z_low_throughput.log'
    data = {
        '/etc/machine-info': 'PRETTY_HOSTNAME=RL1\n',
        '/proc/sys/kernel/random/boot_id': 'boot-1\n',
        '/proc/stat': 'cpu 1 2 3\nbtime 1800000000\n',
        '/proc/321/stat': '321 (python3) ' + ' '.join(['x'] * 19 + ['12500']),
    }
    # Build argv with separators explicitly to avoid octal escapes beside digits.
    data['/proc/321/cmdline'] = b'\0'.join([b'python3', b'-m', b'hardware_testing.scripts.gantry_z_low_throughput',
                                         b'--cycles', b'12500', b'--progress', b'1_4']) + b'\0'
    def read(path, mode='r'):
        if path not in data:
            raise FileNotFoundError(path)
        return io.BytesIO(data[path]) if 'b' in mode else io.StringIO(data[path])
    def file_stat(path):
        if path not in (log, '/proc/321/fd/1'):
            raise FileNotFoundError(path)
        return SimpleNamespace(st_dev=1, st_ino=2, st_mtime=1800000200)
    fake_os = SimpleNamespace(uname=lambda: SimpleNamespace(nodename='robot'),
                              listdir=lambda _: ['321'], stat=file_stat, sysconf=lambda _: 100)
    def imports(name, *args, **kwargs):
        return fake_os if name == 'os' else builtins.__import__(name, *args, **kwargs)
    exec(compile(PROBE, '<pmi-probe>', 'exec'), {'__builtins__': {**vars(builtins), 'open': read, '__import__': imports}})
    result = json.loads(capsys.readouterr().out)
    process = result['channels'][MODES[0]]['processes'][0]
    assert process['started_at'] == 1800000125
    assert process['target'] == '12500' and process['phase'] == '1_4'
