from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass
from typing import Any, Iterator

UPLOAD_MAX_BYTES = 128 * 1024
UPLOAD_MAX_ROWS = 800
UPLOAD_MAX_CELLS = 12_000
UPLOAD_MIN_BYTES = 16 * 1024
UPLOAD_MIN_ROWS = 50


@dataclass
class SheetWriteState:
    confirmed_rows: int = 0
    finished: bool = False
    max_bytes: int = UPLOAD_MAX_BYTES
    max_rows: int = UPLOAD_MAX_ROWS


def raw_value(value: Any) -> Any:
    """Keep numeric CSV cells numeric with RAW, without evaluating input as formulas."""
    if not isinstance(value, str):
        return value
    text = value.strip()
    if not re.fullmatch(r'-?(?:0|[1-9]\d*)(?:\.\d+)?(?:[eE][+-]?\d+)?', text):
        return value
    number = float(text)
    if not math.isfinite(number) or abs(number) > 2**53:
        return value
    return int(text) if re.fullmatch(r'-?\d+', text) else number


def value_chunks(values: list[list[str]], *, start: int = 0, max_bytes: int = UPLOAD_MAX_BYTES,
                 max_rows: int = UPLOAD_MAX_ROWS, max_cells: int = UPLOAD_MAX_CELLS) -> Iterator[tuple[int, list[list[Any]]]]:
    """Bound the actual JSON payload, not just the number of rows."""
    columns = max((len(row) for row in values), default=1)
    rows: list[list[Any]] = []
    size = 1024  # reserve space for the range and request envelope
    offset = start
    for index in range(start, len(values)):
        row = [raw_value(cell) for cell in values[index]]
        row.extend([''] * (columns - len(row)))  # clear missing cells in ragged input
        row_size = len(json.dumps(row, ensure_ascii=True).encode('utf-8')) + 2
        if rows and (size + row_size > max_bytes or len(rows) >= max_rows or (len(rows) + 1) * columns > max_cells):
            yield offset, rows
            offset = index
            rows, size = [], 1024
        rows.append(row)
        size += row_size
    if rows:
        yield offset, rows
