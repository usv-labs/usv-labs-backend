from datetime import date, datetime
from enum import StrEnum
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
    reviewed_by: UUID | None
    reviewed_at: datetime | None
    rejection_reason: str | None
    cancelled_at: datetime | None
    created_at: datetime


class ReservationScope(StrEnum):
    TO_REVIEW = "toReview"  # requests a professor can approve or reject
    MINE = "mine"  # the current user's own bookings and requests


class ReservationPeriod(StrEnum):
    """`scope=mine` tabs: what is still coming up vs. the history."""

    UPCOMING = "upcoming"
    PAST = "past"


class ReservationRequester(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    display_name: str | None
    email: str


class ReservationLaboratory(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    code: str
    name: str


class ReservationReviewItem(ReservationResponse):
    """A request in the professor's review list, with who sent it and for which lab."""

    user: ReservationRequester
    laboratory: ReservationLaboratory


class RejectRequest(BaseModel):
    reason: Annotated[str | None, Field(max_length=1000)] = None


class CancelRequest(BaseModel):
    """Body of `POST /reservations/{id}/cancel`; optional."""

    accept_penalty: bool = Field(
        default=False,
        description="Confirm a late cancellation (less than 24 h before the "
        "start): the reservation is cancelled and a one-week penalty is created",
    )


class PenaltyResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    reason: str
    valid_from: date
    valid_until: date


class CancelResponse(BaseModel):
    reservation: ReservationResponse
    penalty: PenaltyResponse | None = Field(
        description="The penalty created by a late cancellation; null otherwise"
    )
