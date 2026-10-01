"""Feature catalogue and per-principal preferences."""
from fastapi import APIRouter, Header, HTTPException

from models.schemas import FeaturePreferencesResponse, FeaturePreferencesUpdate
from services import feature_access_service


router = APIRouter(prefix="/api/features", tags=["features"])


@router.get("/preferences", response_model=FeaturePreferencesResponse)
def feature_preferences(
    x_database_session: str = Header(..., alias="X-Database-Session"),
) -> dict:
    try:
        return feature_access_service.get_preferences(x_database_session)
    except KeyError as exc:
        raise HTTPException(status_code=401, detail="Session expired. Connect again.") from exc


@router.put("/preferences", response_model=FeaturePreferencesResponse)
def save_feature_preferences(
    body: FeaturePreferencesUpdate,
    x_database_session: str = Header(..., alias="X-Database-Session"),
) -> dict:
    try:
        return feature_access_service.update_preferences(
            x_database_session, body.preferences
        )
    except KeyError as exc:
        raise HTTPException(status_code=401, detail="Session expired. Connect again.") from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
