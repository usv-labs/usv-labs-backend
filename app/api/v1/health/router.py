from fastapi import APIRouter, Response, status
from sqlalchemy import text

from app.database.db import SessionDep

from .schemas import HealthResponse, HealthStatus

health_router = APIRouter(prefix="/health", tags=["Health"])


@health_router.get("", response_model=HealthResponse)
async def health(session: SessionDep, response: Response):
    try:
        await session.execute(text("SELECT 1"))
        database_status = HealthStatus.UP
    except Exception:
        database_status = HealthStatus.DOWN

    if database_status == HealthStatus.DOWN:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE

    return HealthResponse(backend=HealthStatus.UP, database=database_status)
