from __future__ import annotations

import re
import statistics
from datetime import datetime
from pathlib import Path
from functools import lru_cache
from zoneinfo import ZoneInfo

from core.config import DATA_DIR
from modules.aging_validation.dashboard import LifetimeDashboard, number, normalize, status_key
from modules.aging_validation.dashboard_cache import DashboardCache

DEFAULT_SOURCE = "https://docs.google.com/spreadsheets/d/1m4gayVGNkgkgxr_zf_SZHt575BXAuNctoatiJiBzvRE/edit?gid=1000"
MODES = ("low_throughput", "high_throughput_1000")
STAGES = ("1/4 Lifetime", "1/2 Lifetime", "3/4 Lifetime", "1 Lifetime")


def sheet_url(spreadsheet_id, sheet_id):
    return f"https://docs.google.com/spreadsheets/d/{spreadsheet_id}/edit#gid={sheet_id}"


def cell(rows, row, column):
    return str(rows[row][column]).strip() if row < len(rows) and column < len(rows[row]) else ""


def fields(row):
    return {normalize(value).split(" / ")[0]: i for i, value in enumerate(row) if value}


def find_header(rows, required):
    for index, row in enumerate(rows):
        mapping = fields(row)
        if required <= mapping.keys():
            return index, mapping
    return None, {}


def source_identity(source):
    match = re.fullmatch(r"(1/4|1/2|3/4|1)-(.+)-(low_throughput|high_throughput_1000)", source)
    return (f"{match[1]} Lifetime", match[2], match[3]) if match else (None, None, None)


def parse_report(metadata, rows, spreadsheet_id, sheets):
    index, mapping = find_header(rows, {"status", "lifetime", "sn", "mode", "data source sheet"})
    # Chinese bilingual labels use their first segment.
    if index is None:
        index, mapping = find_header(rows, {"status", "lifetime", "sn", "mode", "数据源工作表"})
    if index is None:
        return None
    source_column = mapping.get("数据源工作表", mapping.get("data source sheet"))
    runs, warnings = [], []
    for row_index in range(index + 1, len(rows)):
        stage = cell(rows, row_index, mapping["lifetime"])
        if stage not in STAGES:
            if runs:
                break
            continue
        source = cell(rows, row_index, source_column)
        inferred_stage, inferred_device, inferred_mode = source_identity(source)
        mode = cell(rows, row_index, mapping["mode"]) or inferred_mode
        if mode not in MODES:
            warnings.append(f"row {row_index + 1}: mode_unidentified")
        if inferred_device and inferred_device != metadata["title"]:
            warnings.append(f"row {row_index + 1}: source_device_mismatch")
        if inferred_stage and inferred_stage != stage:
            warnings.append(f"row {row_index + 1}: source_stage_mismatch")

        def value(key):
            return cell(rows, row_index, mapping[key]) if key in mapping else ""

        entry = dict(
            row=row_index + 1,
            stage=stage,
            mode=mode,
            sn=value("sn"),
            source_sheet=source,
            source_sheet_id=sheets.get(source, {}).get("sheetId"),
            status=status_key(value("status")),
            recorded_status=value("status"),
            cycles=number(value("total cycles")),
            hours=number(value("hours")),
            stalls=number(value("total stalls")),
            start=value("start date"),
            end=value("end date"),
            mean=[number(value(f"avg diff {axis} (mm)")) for axis in "xyz"],
            # New reports place precision fields in the task table; older
            # reports retain a separate precision table below it.
            precision=value("综合判定") or value("result") or None,
            max_abs=[number(value(f"diff {axis} max |err| (mm)")) for axis in "xyz"],
            stddev=[number(value(f"diff {axis} stddev (mm)")) for axis in "xyz"],
            xy_threshold=number(value("xy 阈值 (mm)")),
            z_threshold=number(value("z 阈值 (mm)")),
            has_data=False,
        )
        if source and source not in sheets:
            warnings.append(f"{source}: source_sheet_missing")
        if any(str(v).startswith("#") for v in rows[row_index][:source_column + 1]):
            warnings.append(f"row {row_index + 1}: formula_error")
        runs.append(entry)
    precision_index, precision_map = find_header(
        rows, {"diff x mean (mm)", "diff y mean (mm)", "diff z mean (mm)"}
    )
    if precision_index is not None:
        for i in range(precision_index + 1, len(rows)):
            source = cell(
                rows,
                i,
                precision_map.get("数据源工作表", precision_map.get("data source sheet", 16)),
            )
            run = next((r for r in runs if r["source_sheet"] == source and source), None)
            if run is None:
                continue
            run["precision"] = (
                cell(rows, i, precision_map.get("综合判定", precision_map.get("result", 15)))
                or None
            )
            run["max_abs"] = [
                number(cell(rows, i, precision_map.get(f"diff {axis} max |err| (mm)", c)))
                for axis, c in zip("xyz", (4, 7, 10))
            ]
            run["stddev"] = [
                number(cell(rows, i, precision_map.get(f"diff {axis} stddev (mm)", c)))
                for axis, c in zip("xyz", (5, 8, 11))
            ]
            run["xy_threshold"] = number(cell(rows, i, precision_map.get("xy 阈值 (mm)", 13)))
            run["z_threshold"] = number(cell(rows, i, precision_map.get("z 阈值 (mm)", 14)))
    seen = set()
    for run in runs:
        key = (run["stage"], run["mode"])
        if key in seen:
            warnings.append(f"{key}: duplicate_task")
        seen.add(key)
        run["has_data"] = bool((run["cycles"] or 0) > 0 or any(v is not None for v in run["mean"]))
        if run["status"] == "completed" and not run["has_data"]:
            warnings.append(f"{run['source_sheet']}: completed_without_data")
    completed = [run for run in runs if run["status"] == "completed"]
    for run in runs:
        raw = str(run["precision"] or "").strip().upper()
        if raw not in ("PASS", "FAIL"):
            if raw:
                warnings.append(f"{run['source_sheet']}: precision_unconfirmed")
            run["precision"] = None
        else:
            run["precision"] = raw
    results = [run["precision"] for run in runs if run["precision"] in ("PASS", "FAIL")]
    current = next((run for run in runs if run["status"] == "running"), None)

    def total(key):
        return round(sum(run[key] or 0 for run in completed), 6)

    status = "pending"
    if any(run["status"] == "failed" for run in runs):
        status = "failed"
    elif len(completed) == 8:
        status = "completed"
    elif current:
        status = "running"
    elif completed:
        status = "partial"
    return dict(
        sheet_id=metadata["sheetId"],
        name=metadata["title"],
        url=sheet_url(spreadsheet_id, metadata["sheetId"]),
        runs=runs,
        completed_tasks=len(completed),
        total_tasks=8,
        percent=len(completed) / 8 * 100,
        cycles=total("cycles"),
        hours=total("hours"),
        stalls=total("stalls"),
        status=status,
        current_stage=current["stage"] if current else None,
        current_mode=current["mode"] if current else None,
        precision="FAIL" if "FAIL" in results else "PASS" if results else None,
        measured_tasks=sum(run["has_data"] for run in runs),
        warnings=warnings,
    )


class PmiReports(LifetimeDashboard):
    def _fetch(self, spreadsheet_id):
        file = self.driver.get_file_metadata(spreadsheet_id)
        metadata = self.driver.get_sheet_metadata(spreadsheet_id)
        if len(metadata) > 500:
            raise ValueError("too_many_sheets")
        sheets = {item["title"]: item for item in metadata}
        summary = next((s for s in metadata if s["title"] == "设备测试汇总"), None)
        if summary is None:
            raise ValueError("OT3_PMI summary sheet missing: 设备测试汇总")
        rows = self.driver.read_spreadsheet_ranges(
            spreadsheet_id, [f"{self.driver._quote_sheet_title(summary['title'])}!A1:Q200"]
        )[0]
        index, mapping = find_header(rows, {"设备工作表", "报告链接"})
        if index is None:
            index, mapping = find_header(rows, {"device sheet", "report link"})
        if index is None:
            raise ValueError("OT3_PMI device list header missing")
        names = []
        name_column = mapping.get("设备工作表", mapping.get("device sheet"))
        for i in range(index + 1, len(rows)):
            name = cell(rows, i, name_column)
            if name.startswith(("各阶段", "设备工作表", "Lifetime Stage", "Device Sheet")):
                break
            if name and name not in names:
                names.append(name)
        warnings = []
        reports = [
            sheets[name]
            for name in names
            if name in sheets and not re.search("template|模板", name, re.I)
        ]
        warnings.extend(f"{name}: report_missing" for name in names if name not in sheets)
        values = self.driver.read_spreadsheet_ranges(
            spreadsheet_id,
            # The consolidated report puts its source-sheet field in Y.
            [f"{self.driver._quote_sheet_title(s['title'])}!A1:Y200" for s in reports],
        )
        if len(values) != len(reports):
            raise ValueError("Google Sheets returned incomplete OT3_PMI report ranges")
        devices = []
        for item, report_rows in zip(reports, values):
            report = parse_report(item, report_rows, spreadsheet_id, sheets)
            if report:
                devices.append(report)
            else:
                warnings.append(f"{item['title']}: report_schema_invalid")
        if not devices:
            raise ValueError("No OT3_PMI device reports found")
        return dict(
            spreadsheet_id=spreadsheet_id,
            title=file.name,
            url=sheet_url(spreadsheet_id, summary["sheetId"]),
            fetched_at=datetime.now(ZoneInfo("Asia/Shanghai")).isoformat(),
            modified_at=file.modified_time,
            devices=devices,
            stages=list(STAGES),
            modes=list(MODES),
            warnings=warnings,
            summary=dict(
                devices=len(devices),
                running=sum(d["status"] == "running" for d in devices),
                completed_tasks=sum(d["completed_tasks"] for d in devices),
                total_tasks=len(devices) * 8,
                cycles=sum(d["cycles"] for d in devices),
                hours=sum(d["hours"] for d in devices),
                stalls=sum(d["stalls"] for d in devices),
            ),
        )

    def trend(self, source, sheet_id, stage):
        if stage not in STAGES:
            raise ValueError("invalid_stage")
        report = self.load(source)
        device = next((d for d in report["devices"] if d["sheet_id"] == sheet_id), None)
        if device is None:
            raise ValueError("device_not_found")
        runs = [
            r for r in device["runs"] if r["stage"] == stage and r["source_sheet_id"] is not None
        ]
        values = self.driver.read_spreadsheet_ranges(
            report["spreadsheet_id"],
            [f"{self.driver._quote_sheet_title(r['source_sheet'])}!A:N" for r in runs],
        )
        return dict(
            stage=stage,
            series=[
                raw_trend(run["mode"], rows, run["xy_threshold"], run["z_threshold"])
                for run, rows in zip(runs, values)
            ],
        )


def raw_trend(mode, rows, xy_threshold=None, z_threshold=None):
    header_index, mapping = find_header(
        rows, {"cycle", "difference x (mm)", "difference y (mm)", "difference z (mm)"}
    )
    if header_index is None:
        return dict(mode=mode, count=0, points=[], segments=[])
    records = []
    for i in range(header_index + 1, len(rows)):
        cycle = number(cell(rows, i, mapping["cycle"]))
        if cycle is not None:
            records.append(
                dict(
                    cycle=cycle,
                    row=i + 1,
                    stalls=(
                        number(cell(rows, i, mapping["cycle stalls"]))
                        if "cycle stalls" in mapping
                        else None
                    ),
                    values=[
                        number(cell(rows, i, mapping[f"difference {axis} (mm)"])) for axis in "xyz"
                    ],
                )
            )
    count = len(records)
    indices = {0, count - 1} if count else set()
    for start in range(0, count, max(1, count // 50)):
        group = range(start, min(count, start + max(1, count // 50)))
        for axis in range(3):
            valid = [i for i in group if records[i]["values"][axis] is not None]
            if valid:
                indices.add(min(valid, key=lambda i: records[i]["values"][axis]))
                indices.add(max(valid, key=lambda i: records[i]["values"][axis]))
    anomalies = [
        r
        for r in records
        if (r["stalls"] or 0) > 0
        or any(
            threshold is not None and value is not None and abs(value) > threshold
            for value, threshold in zip(r["values"], (xy_threshold, xy_threshold, z_threshold))
        )
    ]
    # Divide the actual records into five consecutive groups, matching the report formulas.
    segments = []
    for i in range(5):
        group = records[i * count // 5 : (i + 1) * count // 5]
        means = []
        for axis in range(3):
            numbers = [r["values"][axis] for r in group if r["values"][axis] is not None]
            means.append(statistics.mean(numbers) if numbers else None)
        segments.append(dict(segment=i + 1, values=means))
    return dict(
        mode=mode,
        count=count,
        points=[records[i] for i in sorted(indices)],
        anomalies=anomalies[:1000],
        anomaly_count=len(anomalies),
        thresholds=[xy_threshold, xy_threshold, z_threshold],
        segments=segments if count else [],
    )


@lru_cache(maxsize=1)
def pmi_reports():
    return PmiReports(cache=DashboardCache(Path(DATA_DIR) / "ot3_pmi_dashboard_cache.sqlite3"))
