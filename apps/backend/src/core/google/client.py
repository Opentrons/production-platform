from __future__ import annotations

import io
import json
import random
import re
import threading
import time
import logging
from dataclasses import dataclass, field
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, TypeVar
from urllib.parse import parse_qs, urlparse, urlencode

from google.auth.exceptions import TransportError
from google.auth.credentials import Credentials as GoogleCredentials
from google.oauth2.credentials import Credentials
from google.oauth2.service_account import Credentials as ServiceAccountCredentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.errors import HttpError
from googleapiclient.http import MediaIoBaseDownload, MediaIoBaseUpload

from core.google.proxy import (
    apply_oauth_proxy,
    build_auth_request,
    build_google_service,
)
from core.google.proxy_manager import google_proxy_manager
from core.google.sheet_upload import (
    SheetWriteState, value_chunks, UPLOAD_MAX_BYTES, UPLOAD_MAX_ROWS, UPLOAD_MIN_BYTES, UPLOAD_MIN_ROWS,
)
from core.config import (
    GOOGLE_CREDENTIALS_PATH,
    GOOGLE_INTERACTIVE_AUTH,
    GOOGLE_SERVICE_ACCOUNT_PATH,
    GOOGLE_TOKEN_PATH,
)


GOOGLE_SCOPES = [
    "https://www.googleapis.com/auth/drive",
    "https://www.googleapis.com/auth/spreadsheets",
]
GOOGLE_WORKSPACE_MIME_PREFIX = "application/vnd.google-apps."
T = TypeVar("T")


class GoogleDriverError(RuntimeError):
    pass


class GoogleConfigurationError(GoogleDriverError):
    pass


@dataclass(frozen=True)
class GoogleSheetCell:
    value: str = ""
    hyperlink: str | None = None
    formula: str | None = None


@dataclass(frozen=True)
class GoogleSheetData:
    spreadsheet_id: str
    sheet_id: int
    title: str
    cells: list[list[GoogleSheetCell]] = field(default_factory=list)
    document_title: str = ""

    @property
    def values(self) -> list[list[str]]:
        return [[cell.value for cell in row] for row in self.cells]


@dataclass(frozen=True)
class GoogleDriveFile:
    id: str
    name: str
    mime_type: str
    size: int | None = None
    created_time: str | None = None
    modified_time: str | None = None
    web_view_link: str | None = None
    description: str | None = None
    parent_path: str = ""
    resource_key: str | None = None
    shortcut_id: str | None = None
    target_mime_type: str | None = None
    target_resource_key: str | None = None


class GoogleDriver:
    def __init__(
        self,
        token_path: Path = GOOGLE_TOKEN_PATH,
        credentials_path: Path = GOOGLE_CREDENTIALS_PATH,
        service_account_path: Path | None = GOOGLE_SERVICE_ACCOUNT_PATH,
        allow_interactive_auth: bool = GOOGLE_INTERACTIVE_AUTH,
        proxy_url: str | None = None,
    ) -> None:
        self.token_path = Path(token_path)
        self.credentials_path = Path(credentials_path)
        self.service_account_path = (
            Path(service_account_path) if service_account_path is not None else None
        )
        self.allow_interactive_auth = allow_interactive_auth
        self._lock = threading.RLock()
        self._credentials: GoogleCredentials | None = None
        self._drive_service = None
        self._sheets_service = None
        self._proxy_url: str | None = None
        self._proxy_version = -1
        self._upload_proxy: tuple[str | None, int] | None = None
        self._upload_network_failures = 0
        self._request_attempts = 0
        self._proxy_override = proxy_url

    def get_sheet_metadata(self, spreadsheet_id: str, *, retry_safe: bool = False) -> list[dict[str, Any]]:
        execute = self._execute_retryable if retry_safe else self._execute
        response = execute(
            lambda: self._sheets_service.spreadsheets().get(
                spreadsheetId=spreadsheet_id,
                fields="sheets(properties(sheetId,title,index,sheetType,gridProperties))",
            )
        )
        return [dict(sheet.get("properties", {})) for sheet in response.get("sheets", [])]

    def export_sheet_range_pdf(self, spreadsheet_id: str, sheet_gid: int, cell_range: str) -> bytes:
        """Export the original grid, including embedded drawings, without editing the sheet."""
        params = urlencode({
            "format": "pdf", "gid": sheet_gid, "range": cell_range, "size": "A3",
            "portrait": "false", "scale": "4", "sheetnames": "false",
            "printtitle": "false", "pagenum": "UNDEFINED", "gridlines": "false",
            "fzr": "false", "top_margin": "0", "bottom_margin": "0",
            "left_margin": "0", "right_margin": "0",
        })
        try:
            with self._lock:
                self._ensure_services()
                response, content = self._drive_service._http.request(
                    f"https://docs.google.com/spreadsheets/d/{spreadsheet_id}/export?{params}",
                    method="GET",
                )
        except Exception as exc:
            raise GoogleDriverError("ECN 截图导出失败，请稍后重试") from exc
        if int(response.status) != 200 or not content.startswith(b"%PDF-"):
            raise GoogleDriverError("无法导出 ECN 截图，请检查单表访问权限")
        return content

    def read_sheet_by_gid(self, spreadsheet_id: str, sheet_gid: int) -> GoogleSheetData:
        metadata = self.get_sheet_metadata(spreadsheet_id)
        selected = next((item for item in metadata if int(item.get("sheetId", -1)) == int(sheet_gid)), None)
        if selected is None:
            raise GoogleDriverError(f"Google Sheet gid 不存在: {sheet_gid}")

        title = str(selected.get("title", ""))
        quoted_title = self._quote_sheet_title(title)
        values_response = self._execute(
            lambda: self._sheets_service.spreadsheets().values().get(
                spreadsheetId=spreadsheet_id,
                range=quoted_title,
                majorDimension="ROWS",
            )
        )
        raw_values = values_response.get("values", [])
        if not raw_values:
            return GoogleSheetData(
                spreadsheet_id=spreadsheet_id,
                sheet_id=sheet_gid,
                title=title,
            )

        row_count = len(raw_values)
        column_count = max(len(row) for row in raw_values)
        grid_range = f"{quoted_title}!A1:{self.column_name(column_count)}{row_count}"
        grid_response = self._execute(
            lambda: self._sheets_service.spreadsheets().get(
                spreadsheetId=spreadsheet_id,
                ranges=[grid_range],
                includeGridData=True,
                fields=(
                    "sheets(data(rowData(values(formattedValue,hyperlink,userEnteredValue))))"
                ),
            )
        )
        sheets = grid_response.get("sheets", [])
        row_data = sheets[0].get("data", [{}])[0].get("rowData", []) if sheets else []
        cells: list[list[GoogleSheetCell]] = []
        for row_index in range(row_count):
            value_row = raw_values[row_index]
            grid_cells = row_data[row_index].get("values", []) if row_index < len(row_data) else []
            cells.append(
                [
                    self._sheet_cell(value_row, grid_cells, column_index)
                    for column_index in range(column_count)
                ]
            )
        return GoogleSheetData(
            spreadsheet_id=spreadsheet_id,
            sheet_id=sheet_gid,
            title=title,
            cells=cells,
        )

    def read_sheet_grid_ranges(self, spreadsheet_id: str, ranges: list[str]) -> list[dict[str, Any]]:
        """Read selected columns with links and row/column offsets in one request."""
        if not ranges or len(ranges) > 50:
            raise ValueError("Expected between 1 and 50 Google Sheet ranges")
        response = self._execute(
            lambda: self._sheets_service.spreadsheets().get(
                spreadsheetId=spreadsheet_id, ranges=ranges, includeGridData=True,
                fields=("sheets(properties(sheetId,title),data(startRow,startColumn,"
                        "rowData(values(formattedValue,hyperlink,userEnteredValue,"
                        "textFormatRuns(format(link)),userEnteredFormat(textFormat(link))))))"),
            )
        )
        return response.get("sheets", [])

    def get_file_metadata(self, file_id_or_url: str) -> GoogleDriveFile:
        file_id = self.parse_drive_file_id(file_id_or_url)
        if not file_id:
            raise GoogleDriverError("无法解析 Google Drive 文件 ID")
        response = self._execute(
            lambda: self._drive_service.files().get(
                fileId=file_id,
                fields=(
                    "id,name,mimeType,size,createdTime,modifiedTime,webViewLink,description,resourceKey"
                ),
                supportsAllDrives=True,
            )
        )
        size = response.get("size")
        return GoogleDriveFile(
            id=response["id"],
            name=response.get("name", file_id),
            mime_type=response.get("mimeType", "application/octet-stream"),
            size=int(size) if size is not None else None,
            created_time=response.get("createdTime"),
            modified_time=response.get("modifiedTime"),
            web_view_link=response.get("webViewLink"),
            description=response.get("description"),
            resource_key=response.get("resourceKey"),
        )

    def read_spreadsheet_values(
        self,
        spreadsheet_id: str,
        range_name: str = "A1:CC200",
    ) -> list[list[str]]:
        """Read a bounded range from the first sheet in a spreadsheet."""
        response = self._execute(
            lambda: self._sheets_service.spreadsheets().values().get(
                spreadsheetId=spreadsheet_id,
                range=range_name,
                majorDimension="ROWS",
                valueRenderOption="FORMATTED_VALUE",
            )
        )
        return [
            [str(value or "") for value in row]
            for row in response.get("values", [])
        ]

    def update_spreadsheet_values(
        self,
        spreadsheet_id: str,
        values_by_range: dict[str, str],
        *, retry_safe: bool = False,
    ) -> None:
        """Write one value to each supplied A1 range in a single request."""

        if not values_by_range:
            return
        execute = self._execute_retryable if retry_safe else self._execute
        execute(
            lambda: self._sheets_service.spreadsheets().values().batchUpdate(
                spreadsheetId=spreadsheet_id,
                body={
                    "valueInputOption": "USER_ENTERED",
                    "data": [
                        {
                            "range": range_name,
                            "majorDimension": "ROWS",
                            "values": [[value]],
                        }
                        for range_name, value in values_by_range.items()
                    ],
                },
            )
        )

    def read_spreadsheet_ranges(self, spreadsheet_id: str, ranges: list[str]) -> list[list[list[str]]]:
        """Read bounded report ranges together without fetching large raw-data sheets."""
        result: list[list[list[str]]] = []
        for start in range(0, len(ranges), 50):
            batch = ranges[start:start + 50]
            response = self._execute(lambda batch=batch: self._sheets_service.spreadsheets().values().batchGet(
                spreadsheetId=spreadsheet_id, ranges=batch,
                majorDimension="ROWS", valueRenderOption="FORMATTED_VALUE",
            ))
            result.extend(item.get("values", []) for item in response.get("valueRanges", []))
        return result

    def delete_spreadsheet_row(self, spreadsheet_id: str, sheet_gid: int, row: int) -> None:
        """Delete one 1-based row from a sheet."""
        self._execute(lambda: self._sheets_service.spreadsheets().batchUpdate(
            spreadsheetId=spreadsheet_id,
            body={"requests": [{"deleteDimension": {"range": {
                "sheetId": sheet_gid, "dimension": "ROWS",
                "startIndex": row - 1, "endIndex": row,
            }}}]},
        ))

    def append_spreadsheet_row(self, spreadsheet_id: str, sheet_title: str, values: list[str]) -> int:
        response = self._execute(lambda: self._sheets_service.spreadsheets().values().append(
            spreadsheetId=spreadsheet_id,
            range=f"{self._quote_sheet_title(sheet_title)}!A:L",
            valueInputOption="USER_ENTERED",
            insertDataOption="INSERT_ROWS",
            body={"values": [values]},
        ))
        updated_range = response.get("updates", {}).get("updatedRange", "")
        match = re.search(r"![A-Z]+(\d+)", updated_range)
        if not match:
            raise GoogleDriverError("写入 ECN 总表后无法确认新行号")
        return int(match.group(1))

    def ensure_sheet(self, spreadsheet_id: str, sheet_title: str) -> None:
        """Create a worksheet when it is missing and leave existing sheets unchanged."""
        if self._find_sheet_metadata(spreadsheet_id, sheet_title) is not None:
            return
        self._execute(lambda: self._sheets_service.spreadsheets().batchUpdate(
            spreadsheetId=spreadsheet_id,
            body={"requests": [{"addSheet": {"properties": {"title": sheet_title}}}]},
        ))

    def replace_sheet_values(self, spreadsheet_id: str, sheet_title: str, values: list[list[str]], *,
                             metadata: list[dict[str, Any]] | None = None,
                             compact_columns: bool = False,
                             state: SheetWriteState | None = None,
                             on_progress: Callable[[int, int], None] | None = None) -> None:
        """Write bounded, idempotent RAW ranges and resume confirmed chunks after failure."""
        state = state if state is not None else SheetWriteState()
        # Checkpoints created by the previous 1.5 MB implementation must also
        # resume with the new limits; confirmed rows themselves are retained.
        state.max_bytes = min(UPLOAD_MAX_BYTES, max(UPLOAD_MIN_BYTES, state.max_bytes))
        state.max_rows = min(UPLOAD_MAX_ROWS, max(UPLOAD_MIN_ROWS, state.max_rows))
        sheets = metadata if metadata is not None else self.get_sheet_metadata(spreadsheet_id)
        existing = next((item for item in sheets if item.get('title') == sheet_title), None)
        if state.finished and existing is not None:
            return
        if existing is None:
            state.finished = False
        quoted = self._quote_sheet_title(sheet_title)
        required_rows = max(len(values), 1)
        required_columns = max((len(row) for row in values), default=1)
        if existing is None:
            self._execute(lambda: self._sheets_service.spreadsheets().batchUpdate(
                spreadsheetId=spreadsheet_id, body={'requests': [{'addSheet': {'properties': {
                    'title': sheet_title, 'gridProperties': {'rowCount': required_rows, 'columnCount': required_columns},
                }}}]},
            ))
            old_rows, old_columns = required_rows, required_columns
            state.confirmed_rows = 0
        else:
            grid = existing.get('gridProperties') or {}
            old_rows, old_columns = int(grid.get('rowCount') or 0), int(grid.get('columnCount') or 0)
            growth = {key: value for key, value, current in [('rowCount', required_rows, old_rows),
                      ('columnCount', required_columns, old_columns)] if value > current}
            if compact_columns and required_columns < old_columns:
                # Only opt-in raw-data replacement may drop obsolete columns.
                # Release columns before row growth: Sheets can validate row
                # expansion at the old width even in a combined properties update.
                growth['columnCount'] = required_columns
            if growth:
                try:
                    if compact_columns and required_columns < old_columns:
                        self._execute_retryable(lambda: self._sheets_service.spreadsheets().batchUpdate(
                            spreadsheetId=spreadsheet_id, body={'requests': [{'updateSheetProperties': {
                                'properties': {'sheetId': existing['sheetId'], 'gridProperties': {'columnCount': required_columns}},
                                'fields': 'gridProperties.columnCount',
                            }}]},
                        ))
                    remaining_growth = {key: value for key, value in growth.items()
                                        if key != 'columnCount' or value >= old_columns}
                    if remaining_growth:
                        self._execute_retryable(lambda: self._sheets_service.spreadsheets().batchUpdate(
                            spreadsheetId=spreadsheet_id, body={'requests': [{'updateSheetProperties': {
                                'properties': {'sheetId': existing['sheetId'], 'gridProperties': remaining_growth},
                                'fields': ','.join(f'gridProperties.{key}' for key in remaining_growth),
                            }}]},
                        ))
                except GoogleDriverError as exc:
                    message = str(exc).lower()
                    if ('单元格' in message and '限制' in message) or ('cell' in message and 'limit' in message):
                        allocated = sum(int((s.get('gridProperties') or {}).get('rowCount') or 0)
                                        * int((s.get('gridProperties') or {}).get('columnCount') or 0) for s in sheets)
                        planned = allocated - old_rows * old_columns + max(old_rows, required_rows) * growth.get('columnCount', old_columns)
                        raise GoogleDriverError(f'Google 表格单元格总量超限，无法扩展“{sheet_title}”。'
                            f'工作簿已分配 {allocated:,} 个单元格，本次扩展后约 {planned:,} 个；'
                            '请归档历史原始数据或释放空白网格后重试。本次扩容失败，未开始后续分块写入。') from exc
                    raise
                if compact_columns:
                    # Removed columns no longer exist and must not appear in
                    # the final stale-range clear (including resumed writes).
                    old_columns = min(old_columns, required_columns)
        end_column = self.column_name(required_columns)
        if on_progress:
            on_progress(state.confirmed_rows, len(values))
        while state.confirmed_rows < len(values):
            start, rows = next(value_chunks(values, start=state.confirmed_rows, max_bytes=state.max_bytes, max_rows=state.max_rows))
            range_name = f'{quoted}!A{start + 1}:{end_column}{start + len(rows)}'
            payload = {'majorDimension': 'ROWS', 'values': rows}
            payload_bytes = len(json.dumps(payload).encode('utf-8'))
            can_split = len(rows) > 1 and (state.max_bytes > UPLOAD_MIN_BYTES or state.max_rows > UPLOAD_MIN_ROWS)
            started = time.monotonic()
            before_attempts = self._request_attempts
            try:
                self._execute_retryable(lambda payload=payload, range_name=range_name: self._sheets_service.spreadsheets().values().update(
                    spreadsheetId=spreadsheet_id, range=range_name, valueInputOption='RAW', body=payload,
                ), split_on_timeout=can_split)
            except GoogleDriverError as exc:
                cause = exc.__cause__ or exc
                if self._is_write_timeout(cause) and can_split:
                    state.max_bytes = max(UPLOAD_MIN_BYTES, state.max_bytes // 2)
                    state.max_rows = max(UPLOAD_MIN_ROWS, state.max_rows // 2)
                    logging.getLogger(__name__).warning('Reducing Sheets chunk after write timeout sheet=%s confirmed_rows=%s max_rows=%s max_bytes=%s attempts=%s seconds=%.2f',
                        sheet_title, state.confirmed_rows, state.max_rows, state.max_bytes,
                        self._request_attempts - before_attempts, time.monotonic() - started)
                    if on_progress:
                        on_progress(state.confirmed_rows, len(values))
                    continue
                raise
            state.confirmed_rows = start + len(rows)
            logging.getLogger(__name__).info('Sheets chunk sheet=%s rows=%s/%s chunk_rows=%s bytes=%s attempts=%s seconds=%.2f',
                sheet_title, state.confirmed_rows, len(values), len(rows), payload_bytes,
                self._request_attempts - before_attempts, time.monotonic() - started)
            if on_progress:
                on_progress(state.confirmed_rows, len(values))
        # Clear only obsolete tail cells, after new values are confirmed. Never clear the
        # entire source before writing: retry must not erase already confirmed chunks.
        stale_ranges = []
        if old_rows > len(values):
            stale_ranges.append(f'{quoted}!A{len(values) + 1}:{self.column_name(max(old_columns, required_columns))}{old_rows}')
        if old_columns > required_columns and values:
            stale_ranges.append(f'{quoted}!{self.column_name(required_columns + 1)}1:{self.column_name(old_columns)}{len(values)}')
        if stale_ranges:
            self._execute_retryable(lambda: self._sheets_service.spreadsheets().values().batchClear(
                spreadsheetId=spreadsheet_id, body={'ranges': stale_ranges},
            ))
        state.finished = True

    def trim_empty_sheet_columns(self, spreadsheet_id: str, sheet_title: str, keep_columns: int) -> int:
        """Release only verified empty trailing columns; preserve formulas/notes.

        Callers must limit this to their raw data sheets. Report sheets and
        protected ranges are never candidates for automatic capacity recovery.
        """
        metadata = self._find_sheet_metadata(spreadsheet_id, sheet_title)
        if not metadata or metadata.get('sheetType', 'GRID') != 'GRID' or keep_columns < 1:
            return 0
        grid = metadata.get('gridProperties') or {}
        rows, columns = int(grid.get('rowCount') or 0), int(grid.get('columnCount') or 0)
        if rows < 1 or columns <= keep_columns or int(grid.get('frozenColumnCount') or 0) > keep_columns:
            return 0
        range_name = f'{self._quote_sheet_title(sheet_title)}!{self.column_name(keep_columns+1)}1:{self.column_name(columns)}{rows}'
        response = self._execute_retryable(lambda: self._sheets_service.spreadsheets().get(
            spreadsheetId=spreadsheet_id, ranges=[range_name], includeGridData=True,
            fields='sheets(properties(sheetId),protectedRanges,data(rowData(values(userEnteredValue,effectiveValue,note,dataValidation))))',
        ))
        sheets = response.get('sheets', [])
        if len(sheets) != 1 or sheets[0].get('properties', {}).get('sheetId') != metadata['sheetId']:
            return 0
        sheet = sheets[0]
        if sheet.get('protectedRanges'):
            return 0
        for block in sheet.get('data', []):
            for row in block.get('rowData', []):
                for cell in row.get('values', []):
                    # A zero, False, or a formula evaluating to "" is content.
                    if cell.get('userEnteredValue') or cell.get('effectiveValue') or cell.get('note') or cell.get('dataValidation'):
                        return 0
        self._execute_retryable(lambda: self._sheets_service.spreadsheets().batchUpdate(
            spreadsheetId=spreadsheet_id, body={'requests': [{'updateSheetProperties': {
                'properties': {'sheetId': metadata['sheetId'], 'gridProperties': {'columnCount': keep_columns}},
                'fields': 'gridProperties.columnCount',
            }}]},
        ))
        reclaimed = rows * (columns - keep_columns)
        logging.getLogger(__name__).info('Released empty raw-sheet columns sheet=%s columns=%s->%s cells=%s',
                                        sheet_title, columns, keep_columns, reclaimed)
        return reclaimed

    @staticmethod
    def _is_write_timeout(exc: Exception) -> bool:
        message = str(exc).lower()
        return 'write operation timed out' in message or 'write timed out' in message

    def _discard_services(self) -> None:
        """Drop broken connections, retaining credentials and the pinned proxy."""
        with self._lock:
            for service in (self._drive_service, self._sheets_service):
                transport = getattr(service, '_http', None)
                session = getattr(transport, 'session', None)
                close = getattr(session or transport, 'close', None)
                if close:
                    try:
                        close()
                    except Exception:
                        pass
            self._drive_service = self._sheets_service = None

    def _execute_retryable(self, request_factory: Callable[[], Any], *, attempts: int = 4,
                           split_on_timeout: bool = False) -> T:
        """One retry policy; never call the legacy failover-and-retry wrapper."""
        for attempt in range(attempts):
            try:
                with self._lock:
                    self._ensure_services()
                    self._request_attempts += 1
                    result = request_factory().execute()
                    self._upload_network_failures = 0
                    return result
            except GoogleConfigurationError:
                raise
            except Exception as exc:
                cause = exc.__cause__ if isinstance(exc, GoogleDriverError) and exc.__cause__ else exc
                retryable = self._should_retry(cause)
                if retryable and not isinstance(cause, HttpError):
                    self._discard_services()
                    self._upload_network_failures += 1
                    # Pin healthy connections; fail over only after repeated real
                    # transport failures, rather than background GET latency scans.
                    if self._upload_network_failures >= 2 and self._proxy_override is None:
                        fallback = google_proxy_manager.failover(self._proxy_url)
                        if fallback and self._upload_proxy is not None:
                            self._upload_proxy = (fallback, google_proxy_manager.current()[1])
                if not retryable or attempt == attempts - 1 or (split_on_timeout and self._is_write_timeout(cause)):
                    if isinstance(exc, GoogleDriverError):
                        raise
                    raise GoogleDriverError(f'Google API 请求失败: {cause}') from cause
                quota_error = isinstance(cause, HttpError) and getattr(cause.resp, 'status', 0) == 429
                delay = min(15.0 * (attempt + 1), 60.0) if quota_error else min(8.0, 2.0**attempt + random.random())
                retry_after = getattr(cause, 'resp', {}).get('retry-after') if isinstance(cause, HttpError) else None
                if retry_after:
                    try:
                        delay = max(delay, min(60.0, float(retry_after)))
                    except (ValueError, TypeError):
                        pass
                logging.getLogger(__name__).warning('Retrying Sheets write attempt=%s delay=%.1fs error=%s', attempt + 2, delay, type(cause).__name__)
                time.sleep(delay)

    def ensure_sheet_capacity(
        self,
        spreadsheet_id: str,
        sheet_title: str,
        *,
        row_count: int,
        column_count: int,
    ) -> None:
        """Expand a worksheet grid before writing a large range."""
        metadata = self._find_sheet_metadata(spreadsheet_id, sheet_title)
        if metadata is None:
            raise GoogleDriverError(f"Google Sheet 工作表不存在: {sheet_title}")
        properties: dict[str, Any] = {"sheetId": int(metadata["sheetId"])}
        fields: list[str] = []
        grid = metadata.get("gridProperties") or {}
        current_rows = int(grid.get("rowCount") or 0)
        current_columns = int(grid.get("columnCount") or 0)
        if row_count > current_rows:
            properties["gridProperties"] = {"rowCount": row_count}
            fields.append("gridProperties.rowCount")
        if column_count > current_columns:
            properties.setdefault("gridProperties", {})["columnCount"] = column_count
            fields.append("gridProperties.columnCount")
        if not fields:
            return
        self._execute(lambda: self._sheets_service.spreadsheets().batchUpdate(
            spreadsheetId=spreadsheet_id,
            body={
                "requests": [{
                    "updateSheetProperties": {
                        "properties": properties,
                        "fields": ",".join(fields),
                    }
                }]
            },
        ))

    def _find_sheet_metadata(self, spreadsheet_id: str, sheet_title: str) -> dict[str, Any] | None:
        return next(
            (item for item in self.get_sheet_metadata(spreadsheet_id) if str(item.get("title", "")) == sheet_title),
            None,
        )

    def write_spreadsheet_row(
        self,
        spreadsheet_id: str,
        sheet_title: str,
        row: int,
        values: list[str],
    ) -> int:
        """Write a complete row at a specific 1-based sheet row."""
        sheet = next((item for item in self.get_sheet_metadata(spreadsheet_id) if item.get("title") == sheet_title), None)
        if not sheet or not sheet.get("gridProperties", {}).get("rowCount"):
            raise GoogleDriverError(f"无法确认 Google 总表行数: {sheet_title}")
        capacity = sheet["gridProperties"]["rowCount"]
        if row > capacity:
            self._execute(lambda: self._sheets_service.spreadsheets().batchUpdate(
                spreadsheetId=spreadsheet_id,
                body={"requests": [{"appendDimension": {
                    "sheetId": sheet["sheetId"], "dimension": "ROWS", "length": row - capacity,
                }}]},
            ))
        self._execute(lambda: self._sheets_service.spreadsheets().values().update(
            spreadsheetId=spreadsheet_id,
            range=f"{self._quote_sheet_title(sheet_title)}!A{row}:L{row}",
            valueInputOption="USER_ENTERED",
            body={"majorDimension": "ROWS", "values": [values]},
        ))
        return row

    def get_file_parent(self, file_id_or_url: str) -> str | None:
        file_id = self.parse_drive_file_id(file_id_or_url)
        if not file_id:
            return None
        response = self._execute(lambda: self._drive_service.files().get(
            fileId=file_id, fields="parents", supportsAllDrives=True,
        ))
        return next(iter(response.get("parents", [])), None)

    def trash_file(self, file_id_or_url: str) -> None:
        file_id = self.parse_drive_file_id(file_id_or_url)
        if not file_id:
            raise GoogleDriverError("无法解析要删除的 Google Drive 文件 ID")
        self._execute(lambda: self._drive_service.files().update(
            fileId=file_id, body={"trashed": True}, fields="id", supportsAllDrives=True,
        ))

    def rename_file(self, file_id_or_url: str, name: str) -> None:
        file_id = self.parse_drive_file_id(file_id_or_url)
        if not file_id:
            raise GoogleDriverError("无法解析要重命名的 Google Drive 文件 ID")
        self._execute(lambda: self._drive_service.files().update(
            fileId=file_id, body={"name": name}, fields="id", supportsAllDrives=True,
        ))

    def read_spreadsheet_preview(
        self,
        spreadsheet_id: str,
        range_name: str = "A1:CC200",
    ) -> GoogleSheetData:
        """Read display values and the first sheet gid in one API request."""
        response = self._execute(
            lambda: self._sheets_service.spreadsheets().get(
                spreadsheetId=spreadsheet_id,
                ranges=[range_name],
                includeGridData=True,
                fields=(
                    "properties(title),sheets(properties(sheetId,title,index),"
                    "data(rowData(values(formattedValue))))"
                ),
            )
        )
        sheets = response.get("sheets", [])
        if not sheets:
            raise GoogleDriverError(f"Google Sheet 不包含工作表: {spreadsheet_id}")
        selected = min(
            sheets,
            key=lambda sheet: int(sheet.get("properties", {}).get("index", 0)),
        )
        properties = selected.get("properties", {})
        data = selected.get("data", [])
        row_data = data[0].get("rowData", []) if data else []
        cells = [
            [
                GoogleSheetCell(value=str(cell.get("formattedValue") or ""))
                for cell in row.get("values", [])
            ]
            for row in row_data
        ]
        return GoogleSheetData(
            spreadsheet_id=spreadsheet_id,
            sheet_id=int(properties.get("sheetId", 0)),
            title=str(properties.get("title") or ""),
            cells=cells,
            document_title=str(response.get("properties", {}).get("title") or ""),
        )

    def read_spreadsheet_previews(
        self,
        spreadsheet_id: str,
        range_name: str = "A1:CC200",
    ) -> list[GoogleSheetData]:
        """Read a bounded preview from every grid sheet in a spreadsheet."""
        metadata_response = self._execute(
            lambda: self._sheets_service.spreadsheets().get(
                spreadsheetId=spreadsheet_id,
                fields=(
                    "properties(title),"
                    "sheets(properties(sheetId,title,index,sheetType))"
                ),
            )
        )
        sheet_properties = sorted(
            (
                dict(sheet.get("properties", {}))
                for sheet in metadata_response.get("sheets", [])
                if str(sheet.get("properties", {}).get("sheetType") or "GRID") == "GRID"
            ),
            key=lambda properties: int(properties.get("index", 0)),
        )
        if not sheet_properties:
            raise GoogleDriverError(f"Google Sheet 不包含工作表: {spreadsheet_id}")

        ranges = [
            f"{self._quote_sheet_title(str(properties.get('title') or ''))}!{range_name}"
            for properties in sheet_properties
        ]
        values_response = self._execute(
            lambda: self._sheets_service.spreadsheets().values().batchGet(
                spreadsheetId=spreadsheet_id,
                ranges=ranges,
                majorDimension="ROWS",
                valueRenderOption="FORMATTED_VALUE",
            )
        )
        value_ranges = list(values_response.get("valueRanges", []))
        document_title = str(metadata_response.get("properties", {}).get("title") or "")
        previews: list[GoogleSheetData] = []
        for index, properties in enumerate(sheet_properties):
            raw_values = value_ranges[index].get("values", []) if index < len(value_ranges) else []
            cells = [
                [GoogleSheetCell(value=str(value or "")) for value in row]
                for row in raw_values
            ]
            previews.append(
                GoogleSheetData(
                    spreadsheet_id=spreadsheet_id,
                    sheet_id=int(properties.get("sheetId", 0)),
                    title=str(properties.get("title") or ""),
                    cells=cells,
                    document_title=document_title,
                )
            )
        return previews

    def list_files_in_folder(
        self,
        folder_id_or_url: str,
        *,
        year: int | None = None,
        recursive: bool = True,
    ) -> list[GoogleDriveFile]:
        """List non-folder files below a Drive folder.

        When ``year`` is provided, only files created during that year are
        returned. Folder traversal itself is never filtered by year.
        """
        root_id = self.parse_drive_file_id(folder_id_or_url)
        if not root_id:
            raise GoogleDriverError("无法解析 Google Drive 文件夹 ID")

        start = datetime(year, 1, 1, tzinfo=timezone.utc) if year is not None else None
        end = datetime(year + 1, 1, 1, tzinfo=timezone.utc) if year is not None else None
        pending: list[tuple[str, str]] = [(root_id, "")]
        visited: set[str] = set()
        file_ids: set[str] = set()
        files: list[GoogleDriveFile] = []

        while pending:
            folder_id, parent_path = pending.pop(0)
            if folder_id in visited:
                continue
            visited.add(folder_id)
            page_token: str | None = None
            while True:
                query = f"'{folder_id}' in parents and trashed = false"
                response = self._execute(
                    lambda query=query, page_token=page_token: self._drive_service.files().list(
                        q=query,
                        pageSize=1000,
                        pageToken=page_token,
                        orderBy="createdTime desc",
                        fields=(
                            "nextPageToken,files("
                            "id,name,mimeType,size,createdTime,modifiedTime,webViewLink,description,parents,resourceKey,"
                            "shortcutDetails(targetId,targetMimeType,targetResourceKey))"
                        ),
                        supportsAllDrives=True,
                        includeItemsFromAllDrives=True,
                    )
                )
                for item in response.get("files", []):
                    mime_type = str(item.get("mimeType") or "application/octet-stream")
                    item_name = str(item.get("name") or item.get("id") or "")
                    item_path = f"{parent_path} / {item_name}" if parent_path else item_name
                    shortcut = item.get("shortcutDetails") or {}
                    target_id = str(shortcut.get("targetId") or item.get("id") or "")
                    target_mime_type = str(shortcut.get("targetMimeType") or "")
                    target_resource_key = str(shortcut.get("targetResourceKey") or "")
                    if mime_type == "application/vnd.google-apps.folder":
                        if recursive and item.get("id"):
                            pending.append((str(item["id"]), item_path))
                        continue
                    if (
                        mime_type == "application/vnd.google-apps.shortcut"
                        and target_mime_type == "application/vnd.google-apps.folder"
                    ):
                        if recursive and target_id:
                            pending.append((target_id, item_path))
                        continue
                    created_time = item.get("createdTime")
                    if year is not None:
                        if not created_time:
                            continue
                        try:
                            created_at = datetime.fromisoformat(str(created_time).replace("Z", "+00:00"))
                        except ValueError:
                            continue
                        if created_at.tzinfo is None:
                            created_at = created_at.replace(tzinfo=timezone.utc)
                        if start is None or end is None or not (start <= created_at < end):
                            continue
                    item_id = target_id
                    if not item_id or item_id in file_ids:
                        continue
                    file_ids.add(item_id)
                    size = item.get("size")
                    files.append(
                        GoogleDriveFile(
                            id=item_id,
                            name=item_name,
                            mime_type=mime_type,
                            size=int(size) if size is not None else None,
                            created_time=str(created_time),
                            modified_time=item.get("modifiedTime"),
                            web_view_link=item.get("webViewLink"),
                            description=item.get("description"),
                            parent_path=parent_path,
                            resource_key=item.get("resourceKey"),
                            shortcut_id=str(item.get("id")) if mime_type == "application/vnd.google-apps.shortcut" else None,
                            target_mime_type=target_mime_type or None,
                            target_resource_key=target_resource_key or None,
                        )
                    )
                page_token = response.get("nextPageToken")
                if not page_token:
                    break

        files.sort(key=lambda item: item.created_time or "", reverse=True)
        return files

    def find_folder(self, parent_id_or_url: str, name: str) -> GoogleDriveFile | None:
        """Find an immediate child folder by its exact name."""

        parent_id = self.parse_drive_file_id(parent_id_or_url)
        if not parent_id:
            raise GoogleDriverError("无法解析 Google Drive 父目录 ID")
        escaped_name = str(name or "").replace("\\", "\\\\").replace("'", "\\'")
        query = (
            f"'{parent_id}' in parents and trashed = false and "
            "mimeType = 'application/vnd.google-apps.folder' and "
            f"name = '{escaped_name}'"
        )
        response = self._execute(
            lambda: self._drive_service.files().list(
                q=query,
                pageSize=2,
                fields="files(id,name,mimeType,createdTime,modifiedTime,webViewLink)",
                supportsAllDrives=True,
                includeItemsFromAllDrives=True,
            )
        )
        items = response.get("files", [])
        if not items:
            return None
        item = items[0]
        return GoogleDriveFile(
            id=str(item["id"]),
            name=str(item.get("name") or name),
            mime_type=str(item.get("mimeType") or "application/vnd.google-apps.folder"),
            created_time=item.get("createdTime"),
            modified_time=item.get("modifiedTime"),
            web_view_link=item.get("webViewLink") or f"https://drive.google.com/drive/folders/{item['id']}",
        )

    def find_folder_by_prefix(
        self,
        parent_id_or_url: str,
        name_prefix: str,
    ) -> GoogleDriveFile | None:
        """Find an immediate child folder whose name starts with a prefix."""

        parent_id = self.parse_drive_file_id(parent_id_or_url)
        if not parent_id:
            raise GoogleDriverError("无法解析 Google Drive 父目录 ID")
        escaped_prefix = str(name_prefix or "").replace("\\", "\\\\").replace("'", "\\'")
        query = (
            f"'{parent_id}' in parents and trashed = false and "
            "mimeType = 'application/vnd.google-apps.folder' and "
            f"name contains '{escaped_prefix}'"
        )
        response = self._execute(
            lambda: self._drive_service.files().list(
                q=query,
                pageSize=100,
                fields="files(id,name,mimeType,createdTime,modifiedTime,webViewLink)",
                supportsAllDrives=True,
                includeItemsFromAllDrives=True,
            )
        )
        item = next(
            (
                candidate
                for candidate in response.get("files", [])
                if str(candidate.get("name") or "").startswith(name_prefix)
            ),
            None,
        )
        if item is None:
            return None
        folder_id = str(item["id"])
        return GoogleDriveFile(
            id=folder_id,
            name=str(item.get("name") or name_prefix),
            mime_type=str(item.get("mimeType") or "application/vnd.google-apps.folder"),
            created_time=item.get("createdTime"),
            modified_time=item.get("modifiedTime"),
            web_view_link=item.get("webViewLink") or f"https://drive.google.com/drive/folders/{folder_id}",
        )

    def upload_csv(self, filename: str, content: bytes, folder_id: str = "", file_id: str = "") -> str:
        metadata = {"name": filename}
        if folder_id and not file_id:
            metadata["parents"] = [folder_id]
        with self._lock:
            self._ensure_services()
            files = self._drive_service.files()
            upload = files.update if file_id else files.create
            result = upload(
                **({"fileId": file_id} if file_id else {}),
                body=metadata, fields="id", supportsAllDrives=True,
                media_body=MediaIoBaseUpload(io.BytesIO(content), mimetype="text/csv"),
            ).execute()
        return result["id"]

    def create_folder(self, parent_id_or_url: str, name: str) -> GoogleDriveFile:
        """Create a Drive folder below the supplied parent."""

        parent_id = self.parse_drive_file_id(parent_id_or_url)
        if not parent_id:
            raise GoogleDriverError("无法解析 Google Drive 父目录 ID")
        response = self._execute(
            lambda: self._drive_service.files().create(
                body={
                    "name": name,
                    "mimeType": "application/vnd.google-apps.folder",
                    "parents": [parent_id],
                },
                fields="id,name,mimeType,createdTime,modifiedTime,webViewLink",
                supportsAllDrives=True,
            )
        )
        folder_id = str(response["id"])
        return GoogleDriveFile(
            id=folder_id,
            name=str(response.get("name") or name),
            mime_type=str(response.get("mimeType") or "application/vnd.google-apps.folder"),
            created_time=response.get("createdTime"),
            modified_time=response.get("modifiedTime"),
            web_view_link=response.get("webViewLink") or f"https://drive.google.com/drive/folders/{folder_id}",
        )

    def copy_file(
        self,
        file_id_or_url: str,
        parent_id_or_url: str,
        name: str,
    ) -> GoogleDriveFile:
        """Copy a Drive file into a folder and return the new file metadata."""

        file_id = self.parse_drive_file_id(file_id_or_url)
        parent_id = self.parse_drive_file_id(parent_id_or_url)
        if not file_id:
            raise GoogleDriverError("无法解析 Google Drive 模板文件 ID")
        if not parent_id:
            raise GoogleDriverError("无法解析 Google Drive 目标目录 ID")
        response = self._execute(
            lambda: self._drive_service.files().copy(
                fileId=file_id,
                body={"name": name, "parents": [parent_id]},
                fields="id,name,mimeType,createdTime,modifiedTime,webViewLink",
                supportsAllDrives=True,
            )
        )
        copied_id = str(response["id"])
        return GoogleDriveFile(
            id=copied_id,
            name=str(response.get("name") or name),
            mime_type=str(response.get("mimeType") or "application/vnd.google-apps.spreadsheet"),
            created_time=response.get("createdTime"),
            modified_time=response.get("modifiedTime"),
            web_view_link=response.get("webViewLink") or f"https://docs.google.com/spreadsheets/d/{copied_id}/edit",
        )

    def download_file_bytes(
        self,
        file_id_or_url: str,
        export_mime_type: str = "application/pdf",
    ) -> tuple[GoogleDriveFile, bytes]:
        metadata = self.get_file_metadata(file_id_or_url)
        try:
            content = self._download_media(metadata, export_mime_type)
        except Exception as exc:
            if not self._should_retry(exc) or not google_proxy_manager.failover(self._proxy_url):
                raise GoogleDriverError(f"Google Drive 文件下载失败: {exc}") from exc
            self._ensure_services(force=True)
            try:
                content = self._download_media(metadata, export_mime_type)
            except Exception as retry_exc:
                raise GoogleDriverError(f"Google Drive 文件下载重试失败: {retry_exc}") from retry_exc
        return metadata, content

    def _download_media(self, metadata: GoogleDriveFile, export_mime_type: str) -> bytes:
        if metadata.mime_type.startswith(GOOGLE_WORKSPACE_MIME_PREFIX):
            request = self._drive_service.files().export_media(
                fileId=metadata.id,
                mimeType=export_mime_type,
            )
        else:
            request = self._drive_service.files().get_media(
                fileId=metadata.id,
                supportsAllDrives=True,
            )

        buffer = io.BytesIO()
        downloader = MediaIoBaseDownload(buffer, request)
        done = False
        while not done:
            _, done = downloader.next_chunk()
        return buffer.getvalue()

    @contextmanager
    def upload_session(self):
        """Reuse this worker's connections and pin its proxy for one upload."""
        with self._lock:
            self._ensure_services()
            self._upload_proxy = (self._proxy_url, self._proxy_version)
            self._upload_network_failures = 0
        try:
            yield self
        finally:
            self._upload_proxy = None

    def _ensure_services(self, force: bool = False) -> None:
        with self._lock:
            default_proxy = (self._proxy_override, 0) if self._proxy_override is not None else google_proxy_manager.current()
            proxy_url, proxy_version = self._upload_proxy if self._upload_proxy is not None else default_proxy
            if (
                not force
                and self._drive_service is not None
                and self._sheets_service is not None
                and proxy_version == self._proxy_version
            ):
                return
            self._discard_services()
            self._proxy_url = proxy_url
            self._proxy_version = proxy_version
            if self._credentials is None or not self._credentials.valid:
                self._credentials = self._load_credentials(self._proxy_url)
            self._drive_service = build_google_service(
                "drive",
                "v3",
                self._credentials,
                proxy_url=self._proxy_url,
            )
            self._sheets_service = build_google_service(
                "sheets",
                "v4",
                self._credentials,
                proxy_url=self._proxy_url,
            )
            if self._proxy_override is not None:
                # requests otherwise lets HTTP(S)_PROXY from the server process
                # override Session.proxies, defeating the explicit comparison.
                for service in (self._drive_service, self._sheets_service):
                    session = getattr(getattr(service, '_http', None), 'session', None)
                    if session is not None:
                        session.trust_env = False
                        auth_session = getattr(getattr(session, '_auth_request', None), 'session', None)
                        if auth_session is not None:
                            auth_session.trust_env = False

    def _load_credentials(self, proxy_url: str | None) -> GoogleCredentials:
        if self.service_account_path is not None and self.service_account_path.exists():
            return ServiceAccountCredentials.from_service_account_file(
                str(self.service_account_path),
                scopes=GOOGLE_SCOPES,
            )

        credentials: Credentials | None = None
        if self.token_path.exists():
            credentials = Credentials.from_authorized_user_file(self.token_path, GOOGLE_SCOPES)

        if credentials and credentials.expired and credentials.refresh_token:
            auth_request = build_auth_request(proxy_url)
            if self._proxy_override is not None and hasattr(auth_request, 'session'):
                auth_request.session.trust_env = False
            credentials.refresh(auth_request)
            self._save_credentials(credentials)

        if credentials and credentials.valid:
            return credentials

        if not self.allow_interactive_auth:
            raise GoogleConfigurationError(
                "Google API 凭据不存在或无效。请配置服务账号 "
                f"{self.service_account_path}，或 OAuth token {self.token_path}。"
            )
        if not self.credentials_path.exists():
            raise GoogleConfigurationError(f"Google OAuth credentials 不存在: {self.credentials_path}")

        flow = InstalledAppFlow.from_client_secrets_file(self.credentials_path, GOOGLE_SCOPES)
        apply_oauth_proxy(flow, proxy_url)
        credentials = flow.run_local_server(port=0)
        self._save_credentials(credentials)
        return credentials

    def _save_credentials(self, credentials: Credentials) -> None:
        self.token_path.parent.mkdir(parents=True, exist_ok=True)
        self.token_path.write_text(credentials.to_json(), encoding="utf-8")

    def _execute(self, request_factory: Callable[[], Any]) -> T:
        # httplib2 transports are not thread-safe. Protect legacy shared clients;
        # lifetime workers use independent clients for bounded file concurrency.
        with self._lock:
            return self._execute_locked(request_factory)

    def _execute_locked(self, request_factory: Callable[[], Any]) -> T:
        self._ensure_services()
        try:
            return request_factory().execute()
        except Exception as exc:
            if not self._should_retry(exc):
                raise GoogleDriverError(f"Google API 请求失败: {exc}") from exc
            fallback_proxy = google_proxy_manager.failover(self._proxy_url)
            if not fallback_proxy:
                raise GoogleDriverError(f"Google API 请求失败: {exc}") from exc
            self._ensure_services(force=True)
            try:
                return request_factory().execute()
            except Exception as retry_exc:
                raise GoogleDriverError(f"Google API 重试失败: {retry_exc}") from retry_exc

    def _should_retry(self, exc: Exception) -> bool:
        if isinstance(exc, HttpError):
            status = getattr(exc.resp, "status", 0)
            return status == 429 or status >= 500
        return isinstance(exc, (TransportError, OSError, TimeoutError))

    def _sheet_cell(
        self,
        raw_row: list[Any],
        grid_cells: list[dict[str, Any]],
        column_index: int,
    ) -> GoogleSheetCell:
        grid_cell = grid_cells[column_index] if column_index < len(grid_cells) else {}
        fallback = raw_row[column_index] if column_index < len(raw_row) else ""
        user_entered = grid_cell.get("userEnteredValue", {})
        return GoogleSheetCell(
            value=str(grid_cell.get("formattedValue", fallback) or ""),
            hyperlink=grid_cell.get("hyperlink"),
            formula=user_entered.get("formulaValue"),
        )

    @staticmethod
    def _quote_sheet_title(title: str) -> str:
        return f"'{title.replace(chr(39), chr(39) * 2)}'"

    @staticmethod
    def column_name(column_count: int) -> str:
        if column_count < 1:
            raise ValueError("column_count must be positive")
        name = ""
        value = column_count
        while value:
            value, remainder = divmod(value - 1, 26)
            name = chr(65 + remainder) + name
        return name

    @staticmethod
    def parse_drive_file_id(url_or_id: str) -> str | None:
        value = str(url_or_id or "").strip()
        if not value:
            return None
        if re.fullmatch(r"[A-Za-z0-9_-]{10,}", value):
            return value

        parsed = urlparse(value)
        path_match = re.search(r"/(?:d|folders)/([A-Za-z0-9_-]+)", parsed.path)
        if path_match:
            return path_match.group(1)
        query_id = parse_qs(parsed.query).get("id")
        if query_id:
            return query_id[0]
        return None
