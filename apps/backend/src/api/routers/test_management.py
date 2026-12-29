from __future__ import annotations

import asyncio
from ipaddress import IPv4Address

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.concurrency import run_in_threadpool

from api.models import TestDataResponse
from core import config
from modules.auth.dependencies import get_auth_service, require_platform_access
from modules.auth.permissions import role_has_module
from modules.data_analysis import data as data_service
from modules.robots import robots as robot_service
from modules.test_management.domain.execution import test_execution_manager
from modules.test_management.domain.execution.manager import (
    TestExecutionLimitError,
    TestExecutionNotFoundError,
    TestExecutionSshError,
    TestExecutionStateError,
)
from modules.test_management.domain.models import (
    ExecutionStatusResponse,
    TestCase,
    TestCaseCreate,
    TestCaseListResponse,
    TestCaseTreeResponse,
    TestCaseUpdate,
    TestExecutionCompleteRequest,
    TestExecutionInputRequest,
    TestExecutionNodeRequest,
    TestExecutionRunResponse,
    TestExecutionStartRequest,
    TestExecutionWaitingInputRequest,
    TestProduct,
    TestProductCreate,
    TestType,
    TestTypeCreate,
)
from modules.test_management.domain.models.domain import DeviceTerminalRequest, ExecutionSummary, TerminalInput, TerminalSize
from modules.test_management.domain.services.test_case_service import (
    TestCaseValidationError,
    test_case_service,
)


router = APIRouter()

@router.get("/test-cases/tree", response_model=TestCaseTreeResponse)
async def get_test_case_tree():
    return test_case_service.get_tree()


@router.post("/test-products", response_model=TestProduct)
async def create_test_product(payload: TestProductCreate):
    try:
        return test_case_service.create_product(payload)
    except TestCaseValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/test-products/{product_id}/types", response_model=TestType)
async def create_test_type(product_id: str, payload: TestTypeCreate):
    try:
        test_type = test_case_service.create_type(product_id, payload)
    except TestCaseValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if test_type is None:
        raise HTTPException(status_code=404, detail="Product not found")
    return test_type


@router.put("/test-products", status_code=204)
def rename_test_product(payload: TestProductCreate) -> Response:
    try:
        if not test_case_service.rename_product(payload):
            raise HTTPException(status_code=404, detail="Product not found")
    except TestCaseValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return Response(status_code=204)


@router.delete("/test-products", status_code=204)
def delete_test_product(product_id: str) -> Response:
    if not test_case_service.delete_product(product_id):
        raise HTTPException(status_code=409, detail="Product is not empty or no longer exists")
    return Response(status_code=204)


@router.put("/test-products/{product_id}/types", status_code=204)
def rename_test_type(product_id: str, test_type: str, payload: TestTypeCreate) -> Response:
    try:
        if not test_case_service.rename_type(product_id, test_type, payload):
            raise HTTPException(status_code=409, detail="Test type already exists or no longer available")
    except TestCaseValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return Response(status_code=204)


@router.delete("/test-products/{product_id}/types", status_code=204)
def delete_test_type(product_id: str, test_type: str) -> Response:
    if not test_case_service.delete_type(product_id, test_type):
        raise HTTPException(status_code=409, detail="Test type is not empty or no longer exists")
    return Response(status_code=204)


@router.get("/test-cases", response_model=TestCaseListResponse)
async def get_test_cases(
    product_id: str | None = None,
    test_type: str | None = None,
    include_archived: bool = False,
):
    return test_case_service.list_cases(
        product_id=product_id,
        test_type=test_type,
        include_archived=include_archived,
    )


@router.post("/test-cases", response_model=TestCase)
async def create_test_case(payload: TestCaseCreate):
    try:
        return test_case_service.create_case(payload)
    except TestCaseValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/test-cases/{case_id}", response_model=TestCase)
async def get_test_case(case_id: str):
    test_case = test_case_service.get_case(case_id)
    if test_case is None:
        raise HTTPException(status_code=404, detail="Test case not found")
    return test_case


@router.put("/test-cases/{case_id}", response_model=TestCase)
async def update_test_case(case_id: str, payload: TestCaseUpdate):
    try:
        test_case = test_case_service.update_case(case_id, payload)
    except TestCaseValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if test_case is None:
        raise HTTPException(status_code=404, detail="Test case not found")
    return test_case


@router.delete("/test-cases/{case_id}", response_model=TestCase)
async def archive_test_case(case_id: str):
    test_case = test_case_service.archive_case(case_id)
    if test_case is None:
        raise HTTPException(status_code=404, detail="Test case not found")
    return test_case


@router.get("/test-execution/status", response_model=ExecutionStatusResponse)
async def get_test_execution_status():
    return test_execution_manager.get_status()


def execution_user(request: Request, user=Depends(require_platform_access), service=Depends(get_auth_service)) -> str:
    if not role_has_module(service.store.get_role_permissions(), user.role, "product_line_tests"):
        raise HTTPException(403, "Production testing permission required")
    if request.path_params.get("run_id", "").startswith("terminal_") and user.role not in {"admin", "engineer"}:
        raise HTTPException(403, "Device terminal access denied")
    return user.id


def owned_run(run_id: str, owner: str = Depends(execution_user)) -> TestExecutionRunResponse:
    try:
        return test_execution_manager.get_run(run_id, owner)
    except TestExecutionNotFoundError as exc:
        raise HTTPException(404, "Test execution run not found") from exc


def active_canvas(run: TestExecutionRunResponse = Depends(owned_run)):
    if run.mode != "canvas" or run.status not in {"running", "waiting_input"}:
        raise HTTPException(409, "No active canvas execution")


@router.get("/test-execution/history-filters")
def test_execution_history_filters(owner: str = Depends(execution_user)) -> list[dict[str, str]]:
    return test_execution_manager.history_filters(owner)


@router.get("/test-execution/runs", response_model=list[ExecutionSummary])
def test_execution_history(
    owner: str = Depends(execution_user),
    offset: int = Query(0, ge=0),
    limit: int = Query(200, ge=1, le=250),
    status: str | None = Query(None),
    mode: str | None = Query(None),
    search: str | None = Query(None),
    product_name: str | None = Query(None),
    test_type: str | None = Query(None),
):
    return test_execution_manager.history(
        owner, offset=offset, limit=limit, status=status, mode=mode, search=search,
        product_name=product_name, test_type=test_type,
    )


@router.post("/robots/{ip}/control/terminal", response_model=TestExecutionRunResponse)
def open_device_terminal(
    ip: IPv4Address,
    payload: DeviceTerminalRequest,
    owner: str = Depends(execution_user),
    user=Depends(require_platform_access),
):
    if user.role not in {"admin", "engineer"}:
        raise HTTPException(403, "Device terminal access denied")
    if config.use_simulated_device_scan():
        raise HTTPException(409, "模拟设备不支持 SSH 终端")
    try:
        robots = robot_service.load_robot_scan_cache(payload.scan_port)["online_robots"]
    except RuntimeError as exc:
        raise HTTPException(503, "无法读取在线设备列表") from exc
    if not any(robot["ip"] == str(ip) and robot.get("online", True) for robot in robots):
        raise HTTPException(400, "请选择在线 Robot，或刷新设备列表后重试")
    try:
        return test_execution_manager.open_device_terminal(str(ip), payload, owner)
    except TestExecutionLimitError as exc:
        raise HTTPException(409, str(exc)) from exc


@router.post("/test-execution/runs", response_model=TestExecutionRunResponse)
def start_test_execution(payload: TestExecutionStartRequest, owner: str = Depends(execution_user)):
    test_case = test_case_service.get_case(payload.case_id)
    if test_case is None:
        raise HTTPException(status_code=404, detail="Test case not found")
    if payload.mode == "xterm":
        robots = robot_service.load_robot_scan_cache()["online_robots"]
        if not payload.device_ip or not any(robot["ip"] == payload.device_ip for robot in robots):
            raise HTTPException(400, "请选择在线 Robot，或刷新设备列表后重试")
    try:
        return test_execution_manager.start_run(payload, test_case, owner)
    except TestExecutionLimitError as exc:
        raise HTTPException(status_code=429, detail=str(exc)) from exc
    except TestExecutionSshError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/test-execution/runs/{run_id}", response_model=TestExecutionRunResponse)
async def get_test_execution_run(
    run_id: str, after: int | None = Query(None, ge=0), owner: str = Depends(execution_user)
):
    try:
        run = test_execution_manager.get_run(run_id, owner, after or 0)
        if after is not None:
            for _ in range(20):
                if run.events or run.status not in {"running", "waiting_input"}:
                    break
                await asyncio.sleep(0.05)
                run = test_execution_manager.get_run(run_id, owner, after)
        return run
    except TestExecutionNotFoundError as exc:
        saved = await run_in_threadpool(test_execution_manager.saved_run, run_id, owner)
        if saved:
            return saved
        raise HTTPException(status_code=404, detail="Test execution run not found") from exc


@router.post("/test-execution/runs/{run_id}/terminal", dependencies=[Depends(owned_run)])
def send_terminal_data(run_id: str, payload: TerminalInput | TerminalSize):
    try:
        test_execution_manager.terminal_io(run_id, payload)
        return Response(status_code=204)
    except TestExecutionNotFoundError as exc:
        raise HTTPException(404, "Test execution run not found") from exc
    except TestExecutionStateError as exc:
        raise HTTPException(409, str(exc)) from exc


@router.post("/test-execution/runs/{run_id}/current-node", response_model=TestExecutionRunResponse, dependencies=[Depends(active_canvas)])
async def set_test_execution_current_node(run_id: str, payload: TestExecutionNodeRequest):
    try:
        return test_execution_manager.set_current_node(run_id, payload.node_id)
    except TestExecutionNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Test execution run not found") from exc


@router.post("/test-execution/runs/{run_id}/wait-input", response_model=TestExecutionRunResponse, dependencies=[Depends(active_canvas)])
async def wait_test_execution_input(run_id: str, payload: TestExecutionWaitingInputRequest):
    try:
        return test_execution_manager.wait_for_input(run_id, payload)
    except TestExecutionNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Test execution run not found") from exc


@router.post("/test-execution/runs/{run_id}/input", response_model=TestExecutionRunResponse, dependencies=[Depends(active_canvas)])
async def submit_test_execution_input(run_id: str, payload: TestExecutionInputRequest):
    try:
        return test_execution_manager.submit_input(run_id, payload)
    except TestExecutionNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Test execution run not found") from exc
    except TestExecutionStateError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.post("/test-execution/runs/{run_id}/complete", response_model=TestExecutionRunResponse, dependencies=[Depends(active_canvas)])
async def complete_test_execution(run_id: str, payload: TestExecutionCompleteRequest):
    try:
        return test_execution_manager.complete_run(run_id, payload)
    except TestExecutionNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Test execution run not found") from exc


@router.post("/test-execution/runs/{run_id}/stop", response_model=TestExecutionRunResponse, dependencies=[Depends(owned_run)])
async def stop_test_execution(run_id: str):
    try:
        return test_execution_manager.stop_run(run_id)
    except TestExecutionNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Test execution run not found") from exc


@router.get("/test-data", response_model=TestDataResponse)
async def get_test_data(
    page: int = 1,
    page_size: int = 20,
    test_type: str | None = None,
):
    return data_service.get_test_data(page=page, page_size=page_size, test_type=test_type)
