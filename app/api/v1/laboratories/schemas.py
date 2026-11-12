from datetime import datetime, time
from uuid import UUID

from pydantic import BaseModel, ConfigDict


class LaboratoryResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    code: str
    name: str
    building: str
    room: str
    capacity: int
    description: str | None
    open_time: time
    close_time: time
    is_active: bool
    created_at: datetime


class LaboratoryCreate(BaseModel):
    # TODO: add validation (Field(...)): string lengths as in the model,
    # capacity > 0, open/close at :00 or :30, close_time > open_time
    code: str
    name: str
    building: str
    room: str
    capacity: int
    description: str | None = None
    open_time: time = time(8, 0)
    close_time: time = time(22, 0)


class LaboratoryUpdate(BaseModel):
    # TODO: all fields optional (PATCH); only the fields sent are changed
    pass
