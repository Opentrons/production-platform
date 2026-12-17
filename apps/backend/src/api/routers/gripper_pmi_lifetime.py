from __future__ import annotations

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, Query
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field

from api.models import GripperPmiLifetimeResponse
from core.google import GoogleDriver, GoogleDriverError
from core.config import GOOGLE_GRIPPER_PMI_SPREADSHEET_ID
from modules.aging_validation.dashboard import LifetimeDashboard
from modules.gripper_pmi_lifetime import GripperPmiLifetimeError, upload_config
from modules.aging_validation.upload_jobs import lifetime_google_driver, lifetime_upload_jobs
from modules.auth.dependencies import require_platform_access
from modules.auth.store import AuthUser
from modules.aging_validation.folder_files import LifetimeFolderFiles, parse_filename
from modules.aging_validation.ot3_files import MAX_OT3_FILE_SIZE, LifetimeOt3Files, check_identity, relative_path, upload_devices
from modules.aging_validation.dashboard_cache import invalidate_dashboard
from modules.aging_validation.run_review import review_life
from modules.robots.files.ssh_client import OpentronsSshError


router = APIRouter(prefix="/production/aging-validation/gripper-pmi-lifetime", tags=["gripper-pmi-lifetime"])
google_driver = GoogleDriver()

dashboard = LifetimeDashboard()


class FolderUploadRequest(BaseModel):
    relative_path: str = Field(min_length=1, max_length=2048)
    size: int = Field(ge=0, le=32 * 1024 * 1024)
    modified_ns: str = Field(pattern=r'^\d{1,30}$')
    serial_number: str = Field(min_length=3, max_length=64)
    progress: str = Field(max_length=32)
    test_type: str = Field(pattern=r'^(life|cap|force)$')
    mode: str = Field(default='Fast', max_length=32)
    next_start_at: str = Field(default='', max_length=64)
    request_key: str = Field(min_length=1, max_length=128)
    review_token: str | None = Field(default=None, pattern=r'^[a-f0-9]{64}$')
    allow_unverified: bool = False
    direct_life: bool = False


class Ot3UploadRequest(BaseModel):
    ip: str = Field(min_length=7, max_length=15)
    relative_path: str = Field(min_length=1, max_length=2048)
    size: int = Field(gt=0, le=MAX_OT3_FILE_SIZE)
    modified_at: int = Field(ge=0)
    serial_number: str = Field(min_length=3, max_length=64)
    progress: str = Field(max_length=32)
    test_type: str = Field(pattern=r'^(life|cap|force)$')
    mode: str = Field(default='Fast', max_length=32)
    next_start_at: str = Field(default='', max_length=64)
    request_key: str = Field(min_length=1, max_length=128)
    review_token: str | None = Field(default=None, pattern=r'^[a-f0-9]{64}$')
    allow_unverified: bool = False
    direct_life: bool = False


class Ot3ReviewSource(BaseModel):
    ip: str = Field(min_length=7, max_length=15)
    relative_path: str = Field(min_length=1, max_length=2048)
    size: int = Field(gt=0, le=MAX_OT3_FILE_SIZE)
    modified_at: int = Field(ge=0)


class UploadReviewTarget(BaseModel):
    serial_number: str = Field(min_length=3, max_length=64)
    progress: str = Field(max_length=32)
    test_type: str = Field(pattern=r'^(life|cap|force)$')
    ot3_file: Ot3ReviewSource | None = None


class UploadReviewRequest(BaseModel):
    targets: list[UploadReviewTarget] = Field(min_length=1, max_length=100)


@router.post('/upload-review')
def review_lifetime_upload(request: UploadReviewRequest, _user: AuthUser = Depends(require_platform_access)):
    try:
        targets = [target.model_dump(exclude={'ot3_file'}) for target in request.targets]
        completions = []
        for target, params in zip(request.targets, targets):
            source = None
            if target.ot3_file:
                reference = target.ot3_file
                path = relative_path(reference.relative_path)
                check_identity(path.name, target.serial_number, target.progress, target.test_type)
                LifetimeOt3Files(reference.ip)
                source = dict(ip=reference.ip, relative=str(path), size=reference.size, modified_at=reference.modified_at)
            completions.append(review_life(params, source) if target.test_type == 'life' else {'completion': 'measurement'})
        previews = lifetime_upload_jobs().review(lifetime_google_driver(), targets)
        return [{**review, **completion} for review, completion in zip(previews, completions)]
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    except (GoogleDriverError, OpentronsSshError) as exc:
        raise HTTPException(502, f'上传预览失败：{exc}') from exc


def direct_life_file(enabled, test_type, filename):
    # Keep the existing direct_life wire flag compatible with older clients.
    if enabled and (test_type not in ('life', 'cap', 'force') or not filename.lower().endswith('.csv')):
        raise ValueError('直接上传仅支持 life、cap、force 类型的 CSV 文件。')
    return enabled


def attach_review(params, token, allow_unverified):
    if token and params['test_type'] != 'life' and not params.get('direct_life'):
        params.update(review_token=token, allow_unverified=allow_unverified)


@router.get('/ot3-devices')
def list_lifetime_ot3_devices():
    return upload_devices()


@router.get('/ot3-folders')
def list_lifetime_ot3_folders(ip: str = Query(..., min_length=7, max_length=15), path: str = Query('', max_length=2048)):
    try:
        return LifetimeOt3Files(ip).folders(path)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    except OpentronsSshError as exc:
        raise HTTPException(502, f'OT3 目录读取失败：{exc}') from exc


@router.get('/ot3-folder-files')
def scan_lifetime_ot3_folder(ip: str = Query(..., min_length=7, max_length=15), path: str = Query('', max_length=2048), all_csv: bool = False):
    try:
        return LifetimeOt3Files(ip).scan(path, all_csv=all_csv)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    except OpentronsSshError as exc:
        raise HTTPException(502, f'OT3 目录扫描失败：{exc}') from exc


@router.post('/ot3-upload-jobs', status_code=202)
def start_ot3_upload(request: Ot3UploadRequest, user: AuthUser = Depends(require_platform_access)):
    try:
        path = relative_path(request.relative_path)
        direct = direct_life_file(request.direct_life, request.test_type, path.name)
        if not direct:
            check_identity(path.name, request.serial_number, request.progress, request.test_type)
        LifetimeOt3Files(request.ip)
        params = dict(serial_number=request.serial_number, test_type=request.test_type, progress=request.progress,
                      mode=request.mode, next_start_at=request.next_start_at, filename=path.name,
                      ot3_source=dict(ip=request.ip, relative=str(path), size=request.size, modified_at=request.modified_at))
        if request.direct_life:
            params['direct_life'] = True
        attach_review(params, request.review_token, request.allow_unverified)
        return lifetime_upload_jobs().start(user.id, request.request_key, params, b'')
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc


@router.get('/folders')
async def list_lifetime_folders(path: str = Query('', max_length=2048)):
    try:
        return await run_in_threadpool(LifetimeFolderFiles().folders, path)
    except (OSError, ValueError) as exc:
        raise HTTPException(422, str(exc)) from exc


@router.get('/folder-files')
async def scan_lifetime_folder(path: str = Query('', max_length=2048)):
    try:
        return await run_in_threadpool(LifetimeFolderFiles().scan, path)
    except (OSError, ValueError) as exc:
        raise HTTPException(422, str(exc)) from exc


@router.post('/folder-upload-jobs', status_code=202)
async def start_folder_upload(request: FolderUploadRequest, user: AuthUser = Depends(require_platform_access)):
    try:
        direct = direct_life_file(request.direct_life, request.test_type, request.relative_path)
        filename, content = await run_in_threadpool(
            LifetimeFolderFiles().read, request.relative_path, request.size, request.modified_ns,
            serial_number=request.serial_number, progress=request.progress, test_type=request.test_type,
            stable=request.test_type != 'life' and not direct, match_identity=not direct,
        )
        params = dict(serial_number=request.serial_number, test_type=request.test_type, progress=request.progress,
                      mode=request.mode, next_start_at=request.next_start_at, filename=filename)
        if request.direct_life:
            params['direct_life'] = True
        attach_review(params, request.review_token, request.allow_unverified)
        return await run_in_threadpool(lifetime_upload_jobs().start, user.id, request.request_key, params, content)
    except (OSError, ValueError) as exc:
        raise HTTPException(409, str(exc)) from exc


@router.post('/upload-jobs', status_code=202)
async def start_upload_job(
    config_file: UploadFile = File(...), serial_number: str = Form(..., max_length=64),
    test_type: str = Form(..., max_length=10), progress: str = Form(..., max_length=32),
    mode: str = Form('Fast', max_length=32), next_start_at: str = Form('', max_length=64),
    request_key: str = Form(..., min_length=1, max_length=128),
    review_token: str | None = Form(None, pattern=r'^[a-f0-9]{64}$'),
    allow_unverified: bool = Form(False),
    direct_life: bool = Form(False),
    user: AuthUser = Depends(require_platform_access),
):
    content = await config_file.read(32 * 1024 * 1024 + 1)
    if len(content) > 32 * 1024 * 1024:
        raise HTTPException(413, '文件超过 32 MB，请拆分后上传。')
    filename = config_file.filename or 'config.csv'
    try:
        direct = direct_life_file(direct_life, test_type, filename)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    if not direct and '_SN-' in filename and '_progress-' in filename:
        identity = parse_filename(filename)
        if identity is None or (identity['serial_number'], identity['progress'], identity['test_type']) != (serial_number.strip(), progress.strip(), test_type):
            raise HTTPException(422, '文件名与设备 SN、进度或测试类型不匹配。')
    params = dict(serial_number=serial_number, test_type=test_type, progress=progress,
                  mode=mode, next_start_at=next_start_at, filename=filename)
    if direct:
        params['direct_life'] = True
    attach_review(params, review_token, allow_unverified)
    try:
        return await run_in_threadpool(lifetime_upload_jobs().start, user.id, request_key, params, content)
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc


@router.get('/upload-jobs')
def list_upload_jobs(user: AuthUser = Depends(require_platform_access)):
    return lifetime_upload_jobs().list(user.id)


@router.get('/upload-jobs/{job_id}')
async def get_upload_job(job_id: str, user: AuthUser = Depends(require_platform_access)):
    try:
        return await run_in_threadpool(lifetime_upload_jobs().get, job_id, user.id)
    except KeyError as exc:
        raise HTTPException(404, '上传任务不存在或已过期。') from exc


@router.post('/upload-jobs/{job_id}/retry', status_code=202)
async def retry_upload_job(job_id: str, user: AuthUser = Depends(require_platform_access)):
    try:
        return await run_in_threadpool(lifetime_upload_jobs().retry, job_id, user.id)
    except KeyError as exc:
        raise HTTPException(404, '上传任务不存在或已过期。') from exc
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc


@router.get('/config')
async def get_upload_config():
    return {
        'spreadsheet_id': GOOGLE_GRIPPER_PMI_SPREADSHEET_ID,
        'url': f'https://docs.google.com/spreadsheets/d/{GOOGLE_GRIPPER_PMI_SPREADSHEET_ID}/edit',
    }


@router.get('/dashboard')
async def get_lifetime_dashboard(source: str = Query(..., min_length=20, max_length=2048), refresh: bool = False):
    try:
        return await run_in_threadpool(dashboard.load, source, refresh)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f'Google Sheets 读取失败：{exc}') from exc


@router.post("/upload", response_model=GripperPmiLifetimeResponse)
async def upload_gripper_pmi_lifetime(
    config_file: UploadFile = File(...),
    serial_number: str = Form(...),
    test_type: str = Form(...),
    progress: str = Form(...),
    mode: str = Form("Fast"),
    next_start_at: str = Form(""),
) -> GripperPmiLifetimeResponse:
    content = await config_file.read()
    try:
        data = await run_in_threadpool(
            upload_config,
            driver=google_driver,
            serial_number=serial_number,
            test_type=test_type,
            progress=progress,
            mode=mode,
            next_start_at=next_start_at,
            filename=config_file.filename or "config.csv",
            content=content,
        )
    except GripperPmiLifetimeError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except GoogleDriverError as exc:
        raise HTTPException(status_code=502, detail=f"Google Sheets 写入失败：{exc}") from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Google Sheets 连接失败，请检查网络代理或 token：{exc}") from exc
    invalidate_dashboard(data.get('spreadsheet_id'))
    return GripperPmiLifetimeResponse(success=True, message="配置数据已上传到对应工作表", data=data)
