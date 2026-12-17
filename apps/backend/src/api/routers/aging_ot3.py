from fastapi import APIRouter, Depends, HTTPException
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field

from api.models import RobotActionResponse, RobotFileListResponse, RobotServerDownloadRequest
from modules.aging_workspace.store import workspace_store
from modules.aging_validation import ot3_download
from modules.robots.files.ssh_client import OpentronsSshError
from modules.aging_validation.live_progress import live_monitor
from modules.aging_validation.scripts import script_runner
from modules.auth.dependencies import require_authenticated_user
from modules.auth.store import AuthUser
from typing import Literal
from modules.aging_validation.automation import automation
from core.google import GoogleDriverError


router = APIRouter(prefix='/production/aging-validation/ot3', tags=['aging-ot3'])


class MonitorDevice(BaseModel):
    ip: str = Field(min_length=7, max_length=45)
    name: str = Field(default='', max_length=120)
    enabled: bool = True
    gripper_sn: str | None = Field(default=None, max_length=128)
    session_id: str | None = Field(default=None, max_length=128)


class StageBinding(BaseModel):
    session_id: str = Field(min_length=1, max_length=128)
    gripper_sn: str = Field(min_length=1, max_length=128)
    phase: str = Field(min_length=1, max_length=40)


class ScriptRequest(BaseModel):
    test_type: Literal['gripper','ot3_pmi'] = 'gripper'
    request_key: str = Field(min_length=1, max_length=128)
    ips: list[str] = Field(min_length=1, max_length=16)
    command: str = Field(min_length=1, max_length=20000)
    timeout: int = Field(default=30, ge=1, le=300)
    progress: str = ''


class ScriptDefinition(BaseModel):
    id: str | None = Field(default=None, max_length=128)
    name: str = Field(min_length=1, max_length=80)
    command: str = Field(min_length=1, max_length=20000)
    description: str = Field(default='', max_length=500)
    tag: Literal['general', 'risk'] = 'general'


class AutomaticRun(BaseModel):
    request_key: str = Field(min_length=1,max_length=128)
    ips: list[str] = Field(min_length=1,max_length=16)
    phase: str
    completed_stage: str | None = Field(default=None, max_length=32)
    mode: Literal['robot', 'rig'] = 'robot'
    cycles: int = Field(ge=1,le=10000000)
    force: float = Field(gt=0,le=100)
    slot: int = Field(ge=1,le=12)
    height: float = Field(gt=0,le=500)
    fast: bool = True
    subfolder: str = Field(default='',max_length=256)
    automatic: bool = True
    batch_id: str = Field(default='', pattern=r'^(?:[A-Za-z0-9-]{1,32})?$')


class NextRunSchedule(BaseModel):
    next_start_at: str = Field(min_length=1, max_length=64)


@router.get('/automation')
def automatic_tasks(user: AuthUser = Depends(require_authenticated_user)):
    return automation().list(user.id)


@router.post('/automation',status_code=202)
def start_automatic_run(request: AutomaticRun,user: AuthUser = Depends(require_authenticated_user)):
    devices={d['ip']:d for d in live_monitor().store.public()['devices']}
    try:
        selected=[devices[ip] for ip in dict.fromkeys(request.ips)]
        return automation().create(user.id,request.request_key,selected,request.phase,
            dict(cycles=request.cycles,force=request.force,slot=request.slot,height=request.height,fast=request.fast),
            request.subfolder, completed_stage=request.completed_stage, mode=request.mode, batch_id=request.batch_id, automatic=request.automatic)
    except (ValueError,KeyError) as exc: raise HTTPException(409,detail={'code':str(exc)}) from exc


@router.post('/automation/{identifier}/retry')
def retry_automatic_run(identifier: str,user: AuthUser = Depends(require_authenticated_user)):
    try: automation().retry(identifier,user.id)
    except (ValueError,KeyError) as exc: raise HTTPException(409,detail={'code':str(exc)}) from exc
    return automation().list(user.id)


@router.post('/automation/{identifier}/end')
def end_automatic_run(identifier: str,user: AuthUser = Depends(require_authenticated_user)):
    try: automation().cancel(identifier,user.id)
    except ValueError as exc: raise HTTPException(409,detail={'code':str(exc)}) from exc
    return automation().list(user.id)


@router.post('/automation/{identifier}/schedule-next')
def schedule_automatic_next_run(identifier: str, request: NextRunSchedule, user: AuthUser = Depends(require_authenticated_user)):
    try:
        return automation().schedule_next(identifier, user.id, request.next_start_at)
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc
    except GoogleDriverError as exc:
        raise HTTPException(502, 'Google 表格排期写入失败，请稍后重试。') from exc


@router.get('/monitor')
def get_live_progress():
    monitor = live_monitor()
    monitor.start()
    return monitor.store.public()


@router.put('/monitor/devices')
def configure_live_device(request: MonitorDevice):
    monitor = live_monitor()
    try:
        monitor.store.configure(request.ip, request.name, request.enabled, gripper_sn=request.gripper_sn, session_id=request.session_id)
    except ValueError as exc:
        raise HTTPException(400, detail={'code': str(exc)}) from exc
    workspace_store().event('gripper','machine_configured',request.model_dump())
    monitor.start()
    return monitor.store.public()


@router.delete('/monitor/devices/{ip}')
def delete_live_device(ip: str):
    live_monitor().store.remove(ip)
    workspace_store().forget('gripper',ip)
    return {'success': True}


@router.post('/monitor/devices/{ip}/stage')
def bind_live_stage(ip: str, request: StageBinding):
    try:
        live_monitor().store.bind(ip, request.session_id, request.gripper_sn, request.phase)
    except ValueError as exc:
        raise HTTPException(409, detail={'code': str(exc)}) from exc
    workspace_store().event('gripper','stage_bound',dict(ip=ip,**request.model_dump()))
    return live_monitor().store.public()


@router.get('/devices/{ip}/files', response_model=RobotFileListResponse)
async def list_aging_ot3_files(ip: str, path: str = '/'):
    try:
        return await run_in_threadpool(ot3_download.list_files, ip, path)
    except OpentronsSshError as exc:
        raise HTTPException(502, detail={'message': f'SSH 目录读取失败: {exc}'}) from exc


@router.post('/devices/{ip}/download', response_model=RobotActionResponse)
async def download_aging_ot3_data(ip: str, request: RobotServerDownloadRequest):
    try:
        data = await run_in_threadpool(ot3_download.download_to_server, ip, request.path, request.local_subfolder)
    except ValueError as exc:
        raise HTTPException(400, detail={'message': str(exc)}) from exc
    except OpentronsSshError as exc:
        raise HTTPException(502, detail={'message': f'SSH 文件下载失败: {exc}'}) from exc
    return RobotActionResponse(success=True, message='文件已保存到服务器', data=data)


@router.get('/scripts')
def list_aging_scripts():
    return script_runner().store.library()


@router.post('/scripts')
def save_aging_script(request: ScriptDefinition):
    try:
        return script_runner().store.save_script(request.name, request.command, request.description, request.tag, request.id)
    except KeyError as exc: raise HTTPException(404, detail={'code': 'not_found'}) from exc
    except ValueError as exc: raise HTTPException(400, detail={'code': str(exc)}) from exc


@router.delete('/scripts/{script_id}')
def delete_aging_script(script_id: str):
    try: script_runner().store.delete_script(script_id)
    except KeyError as exc: raise HTTPException(404, detail={'code': 'not_found'}) from exc
    return {'success': True}


@router.get('/scripts/history')
def aging_script_history(user: AuthUser = Depends(require_authenticated_user)):
    return script_runner().store.history(user.id)


@router.post('/scripts/execute')
def execute_aging_script(request: ScriptRequest, user: AuthUser = Depends(require_authenticated_user)):
    try:
        if request.test_type=='ot3_pmi':
            from modules.ot3_pmi.monitor import pmi_monitor
            devices=pmi_monitor().store.public()['devices']
        else:
            devices = live_monitor().store.public()['devices']
        return script_runner().execute(owner=user.id, request_key=request.request_key, ips=request.ips,
                                       command=request.command, timeout=request.timeout, progress=request.progress, devices=devices)
    except ValueError as exc: raise HTTPException(400, detail={'code': str(exc)}) from exc
