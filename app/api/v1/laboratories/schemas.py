from datetime import datetime, time
from typing import Annotated, Self
from uuid import UUID

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, model_validator

from app.core.enums import SlotState


def _half_hour(value: time) -> time:
    if value.minute not in (0, 30) or value.second or value.microsecond:
        raise ValueError("must be on the hour or half hour (:00 or :30)")
    return value


# Lengths mirror app/database/models/laboratory.py; capacity is a SMALLINT
Code = Annotated[str, Field(min_length=1, max_length=20)]
Name = Annotated[str, Field(min_length=1, max_length=150)]
Building = Annotated[str, Field(min_length=1, max_length=50)]
Room = Annotated[str, Field(min_length=1, max_length=20)]
Capacity = Annotated[int, Field(gt=0, le=32767)]
HalfHour = Annotated[time, AfterValidator(_half_hour)]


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


class LaboratoryEquipmentResponse(BaseModel):
    """One kind of equipment in a laboratory and how many units it has."""

    id: UUID
    name: str
    description: str | None
    quantity: int


class LaboratoryDetailResponse(LaboratoryResponse):
    """GET /laboratories/{id}: the laboratory plus its equipment (informative)."""

    equipment: list[LaboratoryEquipmentResponse]


class TimeSlotResponse(BaseModel):
    start_at: datetime
    end_at: datetime
    state: SlotState
    # the approved reservation holding an OCCUPIED slot; None otherwise
    reservation_id: UUID | None = None


class LaboratoryCreate(BaseModel):
    code: Code
    name: Name
    building: Building
    room: Room
    capacity: Capacity
    description: str | None = None
    open_time: HalfHour = time(8, 0)
    close_time: HalfHour = time(22, 0)

    @model_validator(mode="after")
    def check_hours_order(self) -> Self:
        if self.close_time <= self.open_time:
            raise ValueError("close_time must be after open_time")
        return self


class LaboratoryUpdate(BaseModel):
    """PATCH body: only the fields sent are changed (read with exclude_unset)."""

    code: Code | None = None
    name: Name | None = None
    building: Building | None = None
    room: Room | None = None
    capacity: Capacity | None = None
    description: str | None = None
    open_time: HalfHour | None = None
    close_time: HalfHour | None = None

    @model_validator(mode="after")
    def check_fields(self) -> Self:
        nulls = sorted(
            name
            for name in self.model_fields_set
            if name != "description" and getattr(self, name) is None
        )
        if nulls:
            raise ValueError(f"cannot be null: {', '.join(nulls)}")
        if (
            self.open_time is not None
            and self.close_time is not None
            and self.close_time <= self.open_time
        ):
            raise ValueError("close_time must be after open_time")
        return self
