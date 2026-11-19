from datetime import datetime
from typing import Annotated, Self
from uuid import UUID

from pydantic import (
    AfterValidator,
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    model_validator,
)

from app.core.enums import ReservationStatus


def _half_hour(value: datetime) -> datetime:
    if value.minute not in (0, 30) or value.second or value.microsecond:
        raise ValueError("must be on the hour or half hour (:00 or :30)")
    return value


# Timezone-aware (a naive datetime is rejected) and on a 30-minute boundary,
# like the start_half_hour / end_half_hour checks on `reservations`
SlotBoundary = Annotated[AwareDatetime, AfterValidator(_half_hour)]
# participants is a SMALLINT; the upper bound per lab is its capacity (service)
Participants = Annotated[int, Field(ge=1, le=32767)]


class ReservationCreate(BaseModel):
    laboratory_id: UUID
    start_at: SlotBoundary
    end_at: SlotBoundary
    participants: Participants
    purpose: Annotated[str | None, Field(max_length=255)] = None

    @model_validator(mode="after")
    def check_time_order(self) -> Self:
        if self.end_at <= self.start_at:
            raise ValueError("end_at must be after start_at")
        return self


class ReservationResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    laboratory_id: UUID
    user_id: UUID
    series_id: UUID | None
    start_at: datetime
    end_at: datetime
    participants: int
    purpose: str | None
    status: ReservationStatus
    created_at: datetime
