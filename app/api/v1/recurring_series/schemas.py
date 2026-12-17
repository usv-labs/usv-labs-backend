from datetime import date, datetime, time, timedelta
from typing import Annotated, Self
from uuid import UUID

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, model_validator

from app.api.v1.reservations.schemas import Participants

# one semester: also caps how many reservations a single request inserts
MAX_SERIES_SPAN = timedelta(weeks=26)


def _half_hour(value: time) -> time:
    if value.minute not in (0, 30) or value.second or value.microsecond:
        raise ValueError("must be on the hour or half hour (:00 or :30)")
    return value


# local wall-clock time on a 30-minute boundary, like the series' half_hour check
SlotTime = Annotated[time, AfterValidator(_half_hour)]
# ISO weekday, like the series' iso_day_of_week check
DayOfWeek = Annotated[int, Field(ge=1, le=7, description="1 = Monday … 7 = Sunday")]


class RecurringSeriesCreate(BaseModel):
    laboratory_id: UUID
    day_of_week: DayOfWeek
    start_time: SlotTime
    end_time: SlotTime
    start_date: date
    end_date: date
    participants: Participants
    purpose: Annotated[str | None, Field(max_length=255)] = None

    @model_validator(mode="after")
    def check_order_and_span(self) -> Self:
        if self.end_time <= self.start_time:
            raise ValueError("end_time must be after start_time")
        if self.end_date < self.start_date:
            raise ValueError("end_date must not be before start_date")
        if self.end_date - self.start_date > MAX_SERIES_SPAN:
            raise ValueError("a series can last at most 26 weeks")
        return self


class RecurringSeriesResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    laboratory_id: UUID
    professor_id: UUID
    day_of_week: int
    start_time: time
    end_time: time
    start_date: date
    end_date: date
    reservations_count: int = Field(
        description="Occurrences still booked (APPROVED); cancelled ones don't count"
    )
    created_at: datetime
