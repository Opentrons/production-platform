from fastapi import APIRouter

from modules.aging_workspace.overview import overview
from modules.pipette_aging.monitor import pipette_monitor

router = APIRouter(prefix="/production/aging-validation", tags=["aging-workspace"])


@router.get("/overview")
def progress_overview():
    return overview()


@router.get("/pipettes/monitor")
def pipette_progress():
    return pipette_monitor().store.public()
