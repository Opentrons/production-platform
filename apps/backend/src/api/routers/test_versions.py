from fastapi import APIRouter, HTTPException, Query
from pymongo.errors import PyMongoError

from modules.duro.client import DuroApiError, DuroAuthenticationError
from modules.duro.models import DuroVersionCatalogResponse, DuroVersionComponent, DuroVersionSettingsUpdate
from modules.duro.runtime import duro_service
from modules.duro.version_settings import apply_catalog_settings, update_component_settings


router = APIRouter(prefix="/test-versions", tags=["test-versions"])


@router.get("/duro", response_model=DuroVersionCatalogResponse)
def get_duro_test_versions(
    refresh: bool = Query(default=False, description="Ignore the cached Duro version catalog"),
) -> DuroVersionCatalogResponse:
    try:
        return apply_catalog_settings(duro_service.get_version_catalog(refresh=refresh))
    except DuroAuthenticationError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except DuroApiError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    except (RuntimeError, PyMongoError) as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@router.patch("/duro/component-settings", response_model=DuroVersionComponent)
def patch_duro_version_settings(payload: DuroVersionSettingsUpdate) -> DuroVersionComponent:
    try:
        return update_component_settings(duro_service.get_version_catalog(), payload)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except DuroAuthenticationError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except DuroApiError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    except (RuntimeError, PyMongoError) as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
