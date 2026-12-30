from fastapi import APIRouter, Depends
from fastapi.concurrency import run_in_threadpool

from modules.auth.dependencies import require_authenticated_user
from modules.auth.store import AuthUser
from modules.system import dashboard as dashboard_service

router = APIRouter(prefix="/dashboard", tags=["dashboard"])


@router.get("/summary")
async def dashboard_summary(user: AuthUser = Depends(require_authenticated_user)):
    return await run_in_threadpool(dashboard_service.build_dashboard_summary, user)
