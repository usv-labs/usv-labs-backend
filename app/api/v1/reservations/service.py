from datetime import UTC, datetime
from typing import Annotated
from zoneinfo import ZoneInfo

from fastapi import Depends, HTTPException, status
from sqlalchemy.exc import DBAPIError, IntegrityError

from app.core.enums import ReservationStatus, UserRole
from app.core.settings import settings
from app.database.db import SessionDep
from app.database.models.laboratory import Laboratory
from app.database.models.reservation import Reservation
from app.database.models.user import User

from .schemas import ReservationCreate, ReservationResponse

# EXCLUDE constraint on APPROVED rows: two of them can't overlap in the same lab
OVERLAP_CONSTRAINT = "reservations_no_overlap"
EXCLUSION_VIOLATION = "23P01"  # Postgres SQLSTATE for exclusion_violation
DEADLOCK_DETECTED = "40P01"


def _unprocessable(detail: str) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=detail
    )


def is_overlap_violation(exc: IntegrityError) -> bool:
    """True when the error comes from `reservations_no_overlap`.

    SQLAlchemy wraps the asyncpg exception: the SQLSTATE is on the wrapper,
    the constraint name on the original asyncpg error (its __cause__).
    """
    cause = getattr(exc.orig, "__cause__", None)
    sqlstate = getattr(exc.orig, "sqlstate", None) or getattr(cause, "sqlstate", None)
    constraint = getattr(cause, "constraint_name", None)
    return sqlstate == EXCLUSION_VIOLATION and constraint in (None, OVERLAP_CONSTRAINT)


def is_booking_conflict(exc: DBAPIError) -> bool:
    """The insert lost against another booking of the same slot.

    Two transactions inserting conflicting rows at the same moment wait on each
    other through the EXCLUDE constraint, and Postgres may abort one of them as
    a deadlock (40P01) instead of an exclusion violation. The transaction holds
    a single INSERT, so a deadlock there can only come from a concurrent booking.
    """
    if isinstance(exc, IntegrityError):
        return is_overlap_violation(exc)
    return getattr(exc.orig, "sqlstate", None) == DEADLOCK_DETECTED


class ReservationsService:
    def __init__(self, session: SessionDep):
        self.session = session

    async def create_reservation(
        self, user: User, payload: ReservationCreate
    ) -> ReservationResponse:
        reservation_status = self._status_for(user)
        laboratory = await self._get_active_laboratory(payload)
        self._check_rules(laboratory, payload)

        reservation = Reservation(
            **payload.model_dump(), user_id=user.id, status=reservation_status
        )
        self.session.add(reservation)
        try:
            await self.session.commit()
        except DBAPIError as exc:
            await self.session.rollback()
            # the database is the only place that sees concurrent bookings,
            # so the overlap is detected here, not with a SELECT beforehand
            if is_booking_conflict(exc):
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="RESERVATION_OVERLAP",
                ) from exc
            raise

        await self.session.refresh(reservation)
        return ReservationResponse.model_validate(reservation)

    @staticmethod
    def _status_for(user: User) -> ReservationStatus:
        if user.role == UserRole.PROFESSOR:
            return ReservationStatus.APPROVED  # direct booking, no review
        if user.role == UserRole.STUDENT:
            # TODO(KAN-57): students create a PENDING request (>= 2 participants)
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Student reservation requests are not available yet",
            )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only professors can book a laboratory directly",
        )

    async def _get_active_laboratory(self, payload: ReservationCreate) -> Laboratory:
        laboratory = await self.session.get(Laboratory, payload.laboratory_id)
        if laboratory is None or not laboratory.is_active:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="Laboratory not found"
            )
        return laboratory

    @staticmethod
    def _check_rules(laboratory: Laboratory, payload: ReservationCreate) -> None:
        if payload.start_at <= datetime.now(UTC):
            raise _unprocessable("start_at must be in the future")

        if payload.participants > laboratory.capacity:
            raise _unprocessable(
                f"participants exceeds the laboratory capacity ({laboratory.capacity})"
            )

        # opening hours are local wall-clock times
        tz = ZoneInfo(settings.TIMEZONE)
        start, end = payload.start_at.astimezone(tz), payload.end_at.astimezone(tz)
        if (
            start.date() != end.date()
            or start.time() < laboratory.open_time
            or end.time() > laboratory.close_time
        ):
            raise _unprocessable(
                "the reservation must fit the laboratory hours "
                f"({laboratory.open_time:%H:%M}-{laboratory.close_time:%H:%M})"
            )


def get_reservations_service(session: SessionDep) -> ReservationsService:
    return ReservationsService(session)


ReservationsServiceDep = Annotated[
    ReservationsService, Depends(get_reservations_service)
]
