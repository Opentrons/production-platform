from __future__ import annotations

import csv
import io
import json
import re
from datetime import datetime, timedelta
from typing import Any, Callable
from zoneinfo import ZoneInfo

import yaml

from core.config import GOOGLE_GRIPPER_PMI_SPREADSHEET_ID
from core.google import GoogleDriver, GoogleDriverError
from core.google.sheet_upload import SheetWriteState


TEST_PROGRESS: dict[str, tuple[int, str, str]] = {
    "1/8 Lifetime": (8, "1/8 Lifetime", "1/8"),
    "1/4 Lifetime": (9, "1/4 Lifetime", "1/4"),
    "1/2 Lifetime": (10, "1/2 Lifetime", "1/2"),
    "1 Lifetime": (11, "1 Lifetime", "1"),
    "2 Lifetime": (12, "2 Lifetime", "2"),
    "3 Lifetime": (13, "3 Lifetime", "3"),
}
TEST_TYPES = {"life", "cap", "force"}
TEST_PROGRESS_ORDER = tuple(TEST_PROGRESS)
BASE_CYCLES = 19_500
BASE_DAYS = 4.09
PROGRESS_MULTIPLIERS = {
    "1/8 Lifetime": 1,
    "1/4 Lifetime": 2,
    "1/2 Lifetime": 4,
    "1 Lifetime": 8,
    "2 Lifetime": 16,
    "3 Lifetime": 24,
}


class GripperPmiLifetimeError(ValueError):
    pass


def duration_days(cycles: int) -> float:
    return round(cycles / BASE_CYCLES * BASE_DAYS, 2)


def progress_plan(progress: str, completed_stage: str | None = None) -> dict[str, Any]:
    lifetime = progress.strip()
    if lifetime not in PROGRESS_MULTIPLIERS:
        raise GripperPmiLifetimeError("不支持的测试进度")
    index = TEST_PROGRESS_ORDER.index(lifetime)
    multiplier = PROGRESS_MULTIPLIERS[lifetime]
    if completed_stage is None:
        previous_multiplier = PROGRESS_MULTIPLIERS[TEST_PROGRESS_ORDER[index - 1]] if index else 0
    else:
        completed_stage = completed_stage.strip()
        previous_multiplier = PROGRESS_MULTIPLIERS.get(completed_stage) if completed_stage else 0
        if previous_multiplier is None or previous_multiplier >= multiplier:
            raise GripperPmiLifetimeError('invalid_completed_stage')
    current_total = BASE_CYCLES * multiplier
    current_run = BASE_CYCLES * (multiplier - previous_multiplier)
    next_lifetime = TEST_PROGRESS_ORDER[index + 1] if index + 1 < len(TEST_PROGRESS_ORDER) else None
    next_multiplier = PROGRESS_MULTIPLIERS[next_lifetime] if next_lifetime else None
    next_run = BASE_CYCLES * (next_multiplier - multiplier) if next_multiplier else None
    return {
        "current_total_cycles": current_total,
        "current_run_cycles": current_run,
        "current_duration_days": duration_days(current_run),
        "next_progress": next_lifetime,
        "next_run_cycles": next_run,
        "next_duration_days": duration_days(next_run) if next_run is not None else None,
    }


def _sheet_title(value: str) -> str:
    cleaned = re.sub(r"[:\\?*\[\]]", "-", value.strip())
    cleaned = re.sub(r"\s+", " ", cleaned)
    if not cleaned:
        raise GripperPmiLifetimeError("数据源工作表名称不能为空")
    return cleaned[:100]


def upload_target(serial_number: str, progress: str, test_type: str) -> tuple[str, str]:
    sn = serial_number.strip()
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{2,63}", sn):
        raise GripperPmiLifetimeError("设备 SN 格式不正确")
    kind = test_type.strip().lower()
    if kind not in TEST_TYPES or progress.strip() not in TEST_PROGRESS:
        raise GripperPmiLifetimeError("不支持的测试类型或进度")
    return sn, _sheet_title(f"{TEST_PROGRESS[progress.strip()][2]}-{kind}-{sn}")


def next_run_schedule(progress: str, start_at: str) -> dict[str, Any]:
    plan = progress_plan(progress)
    next_progress = plan['next_progress']
    if not next_progress:
        raise GripperPmiLifetimeError('已到最终寿命阶段')
    value = start_at.strip()
    if not value:
        raise GripperPmiLifetimeError("请输入下一轮开始时间")
    try:
        start = datetime.fromisoformat(value[:-1] + '+00:00' if value.endswith('Z') else value)
        if start.tzinfo is not None:
            start = start.astimezone(ZoneInfo('Asia/Shanghai')).replace(tzinfo=None)
        start = start.replace(second=0, microsecond=0)
        end = start + timedelta(days=plan['next_duration_days'])
    except (ValueError, OverflowError) as exc:
        raise GripperPmiLifetimeError("下一轮开始时间格式不正确") from exc
    return {
        'next_progress': next_progress, 'next_run_cycles': plan['next_run_cycles'],
        'next_duration_days': plan['next_duration_days'],
        'next_start_at': start.isoformat(sep=' ', timespec='minutes'),
        'next_end_at': end.isoformat(sep=' ', timespec='seconds'),
    }


def schedule_after_completed_run(driver, serial_number, progress, start_at):
    sn, _ = upload_target(serial_number, progress, 'life')
    schedule = next_run_schedule(progress, start_at)
    row = TEST_PROGRESS[progress][0]
    next_row = TEST_PROGRESS[schedule['next_progress']][0]
    rows = driver.read_spreadsheet_values(GOOGLE_GRIPPER_PMI_SPREADSHEET_ID, f"'{sn}'!A{row}:B{next_row}")
    if (len(rows) != 2 or any(len(r) != 2 for r in rows) or rows[0][1].strip() != progress
            or rows[1][1].strip() != schedule['next_progress'] or rows[0][0].strip().casefold() not in {'completed', '已完成'}):
        raise GripperPmiLifetimeError('表格未确认当前轮完成或下一轮阶段不匹配，请先检查设备工作表。')
    if rows[1][0].strip().casefold() not in {'pending', '未开始', '待测试', ''}:
        raise GripperPmiLifetimeError('下一轮已开始或结束，不能覆盖排期。')
    driver.update_spreadsheet_values(GOOGLE_GRIPPER_PMI_SPREADSHEET_ID, {
        f"'{sn}'!L{next_row}": schedule['next_start_at'],
        f"'{sn}'!M{next_row}": schedule['next_end_at'],
    }, retry_safe=True)
    return schedule


def _cell(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False)
    return str(value)


def parse_config_rows(filename: str, content: bytes) -> list[list[str]]:
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise GripperPmiLifetimeError("配置文件必须使用 UTF-8 编码") from exc
    suffix = filename.lower().rsplit(".", 1)[-1] if "." in filename else ""
    if suffix in {"json", "yaml", "yml"}:
        try:
            parsed = json.loads(text) if suffix == "json" else yaml.safe_load(text)
        except Exception as exc:
            raise GripperPmiLifetimeError(f"配置文件解析失败：{exc}") from exc
        if isinstance(parsed, dict) and isinstance(parsed.get("rows"), list):
            parsed = parsed["rows"]
        if isinstance(parsed, list):
            if not parsed:
                return []
            if all(isinstance(item, dict) for item in parsed):
                keys = list(dict.fromkeys(key for item in parsed for key in item.keys()))
                return [[_cell(key) for key in keys]] + [[_cell(item.get(key)) for key in keys] for item in parsed]
            return [[_cell(item) for item in parsed]]
        if isinstance(parsed, dict):
            return [["key", "value"]] + [[_cell(key), _cell(value)] for key, value in parsed.items()]
        return [[_cell(parsed)]]
    rows = list(csv.reader(io.StringIO(text)))
    if rows:
        return [[_cell(cell) for cell in row] for row in rows]
    return [[line] for line in text.splitlines() if line.strip()]


def upload_config(
    *,
    driver: GoogleDriver,
    serial_number: str,
    test_type: str,
    progress: str,
    mode: str,
    next_start_at: str = "",
    filename: str,
    content: bytes,
    write_state: SheetWriteState | None = None,
    on_progress: Callable[[int, int], None] | None = None,
    advance_next_stage: bool = True,
    completed_stage: str | None = None,
) -> dict[str, Any]:
    sn = serial_number.strip()
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{2,63}", sn):
        raise GripperPmiLifetimeError("设备 SN 格式不正确")
    normalized_type = test_type.strip().lower()
    if normalized_type not in TEST_TYPES:
        raise GripperPmiLifetimeError("不支持的测试类型，请选择 life、cap 或 force")
    stage = TEST_PROGRESS.get(progress.strip())
    if stage is None:
        raise GripperPmiLifetimeError("不支持的测试进度")
    status = "Completed"
    plan = progress_plan(progress, completed_stage)
    next_progress = plan["next_progress"] if advance_next_stage and normalized_type == "life" else None
    next_start_value = next_end_value = None
    if next_progress:
        schedule = next_run_schedule(progress, next_start_at)
        next_start_value, next_end_value = schedule['next_start_at'], schedule['next_end_at']
    rows = parse_config_rows(filename, content)
    if not rows:
        raise GripperPmiLifetimeError("配置文件没有可写入的数据")

    metadata = driver.get_sheet_metadata(GOOGLE_GRIPPER_PMI_SPREADSHEET_ID, retry_safe=True)
    target_metadata = next((item for item in metadata if item.get('title') == sn), None)
    if target_metadata is None:
        raise GripperPmiLifetimeError(f"找不到设备工作表：{sn}")
    row, lifetime, progress_slug = stage
    source_title = _sheet_title(f"{progress_slug}-{normalized_type}-{sn}")
    try:
        driver.replace_sheet_values(GOOGLE_GRIPPER_PMI_SPREADSHEET_ID, source_title, rows,
                                    metadata=metadata, compact_columns=True, state=write_state, on_progress=on_progress)
    except GoogleDriverError as exc:
        if '单元格总量超限' not in str(exc):
            raise
        # Historical life CSVs have nine columns. Never trim report worksheets,
        # unrelated sheets or any trailing column containing a value/formula.
        fresh = driver.get_sheet_metadata(GOOGLE_GRIPPER_PMI_SPREADSHEET_ID, retry_safe=True)
        reclaimed = 0
        for sheet in fresh:
            grid = sheet.get('gridProperties') or {}
            if (sheet.get('title') != source_title and
                re.fullmatch(r'(?:1/8|1/4|1/2|1|2|3)-life-[A-Za-z0-9][A-Za-z0-9._-]{2,63}', sheet.get('title', ''))
                and int(grid.get('rowCount') or 0) > 10000 and int(grid.get('columnCount') or 0) > 9):
                reclaimed += driver.trim_empty_sheet_columns(GOOGLE_GRIPPER_PMI_SPREADSHEET_ID, sheet['title'], 9)
        if not reclaimed:
            raise
        metadata = driver.get_sheet_metadata(GOOGLE_GRIPPER_PMI_SPREADSHEET_ID, retry_safe=True)
        driver.replace_sheet_values(GOOGLE_GRIPPER_PMI_SPREADSHEET_ID, source_title, rows,
                                    metadata=metadata, compact_columns=True, state=write_state, on_progress=on_progress)

    # The report-stage status/progress belongs to the lifetime run. Cap/force
    # files populate their fixed source worksheets without advancing the stage.
    updates: dict[str, str] = {}
    if normalized_type == "life":
        updates = {
            f"'{sn}'!A{row}": status,
            f"'{sn}'!B{row}": lifetime,
            f"'{sn}'!D{row}": mode.strip() or "Fast",
        }

    if next_progress and next_start_value is not None and next_end_value is not None:
        next_row = TEST_PROGRESS[next_progress][0]
        updates[f"'{sn}'!A{next_row}"] = "In Progress"
        updates[f"'{sn}'!L{next_row}"] = next_start_value
        updates[f"'{sn}'!M{next_row}"] = next_end_value
    if updates:
        driver.update_spreadsheet_values(GOOGLE_GRIPPER_PMI_SPREADSHEET_ID, updates, retry_safe=True)
    return {
        "spreadsheet_id": GOOGLE_GRIPPER_PMI_SPREADSHEET_ID,
        "serial_number": sn,
        "test_type": normalized_type,
        "progress": lifetime,
        "status": status,
        **plan,
        "next_start_at": next_start_value,
        "next_end_at": next_end_value,
        "source_sheet": source_title,
        "target_sheet": sn,
        "target_row": row,
        "rows_written": len(rows),
        "source_url": f"https://docs.google.com/spreadsheets/d/{GOOGLE_GRIPPER_PMI_SPREADSHEET_ID}/edit",
    }
