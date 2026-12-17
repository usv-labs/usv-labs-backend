import uuid
from datetime import UTC, date, datetime, timedelta
from typing import Annotated
from zoneinfo import ZoneInfo

from fastapi import Depends, HTTPException, status
from sqlalchemy import and_, func, or_, select, update
from sqlalchemy.exc import DBAPIError

from app.api.v1.reservations.service import (
    _conflict,
    _unprocessable,
    is_booking_conflict,
)
from app.core.enums import ReservationStatus, UserRole
from app.core.settings import settings
from app.database.db import SessionDep
from app.database.models.laboratory import Laboratory
from app.database.models.reservation import RecurringSeries, Reservation
from app.database.models.user import User

from .schemas import RecurringSeriesCreate, RecurringSeriesResponse

# (start, end) of one weekly occurrence, timezone-aware
Occurrence = tuple[datetime, datetime]


def _booked_count():
    """Occurrences of a series that are still booked (correlated subquery)."""
    return (
        select(func.count(Reservation.id))
        .where(
            Reservation.series_id == RecurringSeries.id,
            Reservation.status == ReservationStatus.APPROVED,
        )
        .scalar_subquery()
    )


def occurrences(payload: RecurringSeriesCreate, tz: ZoneInfo) -> list[Occurrence]:
    """Every `day_of_week` from start_date to end_date, at the local hours.

    The hours are local wall-clock times, so each date is combined in the
    lab's timezone: a booking at 10:00 stays at 10:00 across a DST change.
    """
    offset = (payload.day_of_week - payload.start_date.isoweekday()) % 7
    day = payload.start_date + timedelta(days=offset)
    result = []
    while day <= payload.end_date:
        result.append(
            (
                datetime.combine(day, payload.start_time, tz),
                datetime.combine(day, payload.end_time, tz),
            )
        )
        day += timedelta(weeks=1)
    return result


class RecurringSeriesService:
    def __init__(self, session: SessionDep):
        self.session = session

    async def create(
        self, user: User, payload: RecurringSeriesCreate
    ) -> RecurringSeriesResponse:
        self._require_professor(user)
        laboratory = await self._get_active_laboratory(payload.laboratory_id)
        tz = ZoneInfo(settings.TIMEZONE)
        weeks = occurrences(payload, tz)
        self._check_rules(laboratory, payload, weeks)
        await self._check_free(payload.laboratory_id, weeks, tz)

        series = RecurringSeries(
            laboratory_id=payload.laboratory_id,
            professor_id=user.id,
            day_of_week=payload.day_of_week,
            start_time=payload.start_time,
            end_time=payload.end_time,
            start_date=payload.start_date,
            end_date=payload.end_date,
        )
        self.session.add(series)
        await self.session.flush()  # the reservations need series.id
        self.session.add_all(
            Reservation(
                laboratory_id=payload.laboratory_id,
                user_id=user.id,
                series_id=series.id,
                start_at=start,
                end_at=end,
                participants=payload.participants,
                purpose=payload.purpose,
                status=ReservationStatus.APPROVED,  # a professor books directly
            )
            for start, end in weeks
        )
        try:
            await self.session.commit()
        except DBAPIError as exc:
            await self.session.rollback()
            # a booking made between the check above and this commit: the
            # no-overlap constraint rejects the whole series
            if is_booking_conflict(exc):
                raise _conflict("RESERVATION_OVERLAP") from exc
            raise

        await self.session.refresh(series)
        return self._response(series, len(weeks))

    async def list_mine(self, user: User) -> list[RecurringSeriesResponse]:
        self._require_professor(user)
        rows = await self.session.execute(
            select(RecurringSeries, _booked_count())
            .where(RecurringSeries.professor_id == user.id)
            .order_by(RecurringSeries.start_date.desc(), RecurringSeries.created_at)
        )
        return [self._response(series, count) for series, count in rows]

    async def cancel(self, user: User, series_id: uuid.UUID) -> None:
        """Cancel the future occurrences; past ones stay as history."""
        # row lock: cancelling twice at once is serialized
        series = await self.session.get(
            RecurringSeries, series_id, with_for_update=True
        )
        if series is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="Series not found"
            )
        if series.professor_id != user.id:
            await self.session.rollback()  # release the lock
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Only the professor who created the series can cancel it",
            )

        now = datetime.now(UTC)
        await self.session.execute(
            update(Reservation)
            .where(
                Reservation.series_id == series.id,
                Reservation.status == ReservationStatus.APPROVED,
                Reservation.start_at > now,
            )
            .values(status=ReservationStatus.CANCELLED, cancelled_at=now)
        )
        await self.session.commit()

    async def _check_free(
        self, laboratory_id: uuid.UUID, weeks: list[Occurrence], tz: ZoneInfo
    ) -> None:
        """All or nothing: name every week that is already booked."""
        taken = await self.session.scalars(
            select(Reservation.start_at)
            .where(
                Reservation.laboratory_id == laboratory_id,
                Reservation.status == ReservationStatus.APPROVED,
                or_(
                    *(
                        and_(Reservation.start_at < end, Reservation.end_at > start)
                        for start, end in weeks
                    )
                ),
            )
            .order_by(Reservation.start_at)
        )
        dates = sorted({start.astimezone(tz).date() for start in taken})
        if dates:
            raise _conflict("SERIES_OVERLAP: " + ", ".join(map(date.isoformat, dates)))

    @staticmethod
    def _check_rules(
        laboratory: Laboratory,
        payload: RecurringSeriesCreate,
        weeks: list[Occurrence],
    ) -> None:
        if not weeks:
            raise _unprocessable("no day between start_date and end_date matches")
        if weeks[0][0] <= datetime.now(UTC):
            raise _unprocessable("the first occurrence must be in the future")
        if payload.participants > laboratory.capacity:
            raise _unprocessable(
                f"participants exceeds the laboratory capacity ({laboratory.capacity})"
            )
        if (
            payload.start_time < laboratory.open_time
            or payload.end_time > laboratory.close_time
        ):
            raise _unprocessable(
                "the reservation must fit the laboratory hours "
                f"({laboratory.open_time:%H:%M}-{laboratory.close_time:%H:%M})"
            )

    async def _get_active_laboratory(self, laboratory_id: uuid.UUID) -> Laboratory:
        laboratory = await self.session.get(Laboratory, laboratory_id)
        if laboratory is None or not laboratory.is_active:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="Laboratory not found"
            )
        return laboratory

    @staticmethod
    def _require_professor(user: User) -> None:
        if user.role != UserRole.PROFESSOR:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Only professors can book a laboratory every week",
            )

    @staticmethod
    def _response(series: RecurringSeries, count: int) -> RecurringSeriesResponse:
        return RecurringSeriesResponse(
            id=series.id,
            laboratory_id=series.laboratory_id,
            professor_id=series.professor_id,
            day_of_week=series.day_of_week,
            start_time=series.start_time,
            end_time=series.end_time,
            start_date=series.start_date,
            end_date=series.end_date,
            reservations_count=count,
            created_at=series.created_at,
        )


def get_recurring_series_service(session: SessionDep) -> RecurringSeriesService:
    return RecurringSeriesService(session)


RecurringSeriesServiceDep = Annotated[
    RecurringSeriesService, Depends(get_recurring_series_service)
]
