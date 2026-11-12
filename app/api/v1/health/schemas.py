from enum import StrEnum

from pydantic import BaseModel


class HealthStatus(StrEnum):
    UP = "up"
    DOWN = "down"


class HealthResponse(BaseModel):
    backend: HealthStatus
    database: HealthStatus
