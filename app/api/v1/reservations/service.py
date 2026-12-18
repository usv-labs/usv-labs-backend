import uuid
from datetime import UTC, date, datetime, timedelta
from typing import Annotated
from zoneinfo import ZoneInfo

from fastapi import Depends, HTTPException, status
from sqlalchemy import Select, and_, not_, or_, select
from sqlalchemy.exc import DBAPIError, IntegrityError

from app.api.v1.notifications.notifier import (
    notify_request_approved,
    notify_request_rejected,
    notify_reservation_cancelled,
)
from app.core.enums import ReservationStatus, UserRole
from app.core.settings import settings
from app.database.db import SessionDep
from app.database.models.laboratory import Laboratory
from app.database.models.notification import Penalty
from app.database.models.reservation import Reservation
from app.database.models.user import User
from app.utils.pagination import Page, PaginationParams, paginate

from .schemas import (
    CancelResponse,
    PenaltyResponse,
    ReservationCreate,
    ReservationLaboratory,
    ReservationPeriod,
    ReservationRequester,
    ReservationResponse,
    ReservationReviewItem,
)

# "Upcoming" in the user's own list: booked, or just answered no, until it ends
_ANSWERED = (ReservationStatus.APPROVED, ReservationStatus.REJECTED)

# EXCLUDE constraint on APPROVED rows: two of them can't overlap in the same lab
OVERLAP_CONSTRAINT = "reservations_no_overlap"
EXCLUSION_VIOLATION = "23P01"  # Postgres SQLSTATE for exclusion_violation
DEADLOCK_DETECTED = "40P01"
# a student request needs at least this many people (the lab is shared)
MIN_STUDENT_PARTICIPANTS = 2

# cancelling an APPROVED booking less than this before its start is "late":
# it needs the user's confirmation and blocks new bookings for a week
LATE_CANCELLATION_WINDOW = timedelta(hours=24)
PENALTY_DAYS = 7
PENALTY_REASON = "Anulare cu mai puțin de 24 de ore înainte"
_CANCELLABLE = (ReservationStatus.PENDING, ReservationStatus.APPROVED)


def _unprocessable(detail: str) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=detail
    )


def _conflict(detail: str) -> HTTPException:
    return HTTPException(status_code=status.HTTP_409_CONFLICT, detail=detail)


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
    """The write lost against another approved reservation of the same slot.

    Two transactions writing conflicting APPROVED rows at the same moment wait on
    each other through the EXCLUDE constraint, and Postgres may abort one of them
    as a deadlock (40P01) instead of an exclusion violation. Each transaction
    here writes a single reservation, so a deadlock can only come from a
    concurrent booking or approval of an overlapping slot.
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
        if reservation_status == ReservationStatus.PENDING:
            await self._check_student_request(user, payload)

        reservation = Reservation(
            **payload.model_dump(), user_id=user.id, status=reservation_status
        )
        self.session.add(reservation)
        return await self._save(reservation)

    async def list_to_review(
        self,
        user: User,
        params: PaginationParams,
        reservation_status: ReservationStatus,
    ) -> Page[ReservationReviewItem]:
        """Upcoming requests every professor can review, soonest first."""
        self._require_professor(user)
        statement = (
            select(Reservation)
            .where(
                Reservation.status == reservation_status,
                Reservation.start_at > datetime.now(UTC),
            )
            .order_by(Reservation.start_at, Reservation.created_at)
        )
        return await self._page_of_items(statement, params)

    async def list_mine(
        self, user: User, params: PaginationParams, period: ReservationPeriod
    ) -> Page[ReservationReviewItem]:
        """The user's own reservations: what's coming up (soonest first, with
        rejected requests so the student sees the answer) or the history.

        Nothing marks unanswered requests EXPIRED yet, so a PENDING request
        whose slot has started can no longer be approved: it goes to the
        history and is returned as EXPIRED.
        """
        now = datetime.now(UTC)
        upcoming = or_(
            and_(
                Reservation.status == ReservationStatus.PENDING,
                Reservation.start_at > now,
            ),
            and_(Reservation.status.in_(_ANSWERED), Reservation.end_at > now),
        )
        statement = select(Reservation).where(Reservation.user_id == user.id)
        # created_at and id break ties, so offset pagination stays stable
        # (e.g. a cancelled slot booked again starts at the same time)
        if period == ReservationPeriod.UPCOMING:
            statement = statement.where(upcoming).order_by(
                Reservation.start_at, Reservation.created_at, Reservation.id
            )
        else:
            statement = statement.where(not_(upcoming)).order_by(
                Reservation.start_at.desc(),
                Reservation.created_at.desc(),
                Reservation.id.desc(),
            )
        page = await self._page_of_items(statement, params)
        for item in page.items:
            if item.status == ReservationStatus.PENDING and item.start_at <= now:
                item.status = ReservationStatus.EXPIRED
        return page

    async def _page_of_items(
        self, statement: Select[tuple[Reservation]], params: PaginationParams
    ) -> Page[ReservationReviewItem]:
        """Paginate reservations and attach who sent each one and the lab."""
        reservations, total = await paginate(self.session, statement, params)

        users = await self._by_id(User, {r.user_id for r in reservations})
        labs = await self._by_id(Laboratory, {r.laboratory_id for r in reservations})
        items = [
            ReservationReviewItem(
                **ReservationResponse.model_validate(r).model_dump(),
                user=ReservationRequester.model_validate(users[r.user_id]),
                laboratory=ReservationLaboratory.model_validate(labs[r.laboratory_id]),
            )
            for r in reservations
        ]
        return Page.create(items, total, params)

    async def approve(
        self, user: User, reservation_id: uuid.UUID
    ) -> ReservationResponse:
        self._require_professor(user)
        reservation = await self._get_pending_for_review(reservation_id)
        if reservation.start_at <= datetime.now(UTC):
            raise _conflict("RESERVATION_ALREADY_STARTED")

        reservation.status = ReservationStatus.APPROVED
        self._mark_reviewed(reservation, user)
        # committed with the approval: gone if the overlap check rolls it back
        await notify_request_approved(self.session, reservation)
        # the slot may have been booked since the request was sent: the
        # no-overlap constraint checks it again when the row becomes APPROVED
        return await self._save(reservation)

    async def reject(
        self, user: User, reservation_id: uuid.UUID, reason: str | None
    ) -> ReservationResponse:
        self._require_professor(user)
        reservation = await self._get_pending_for_review(reservation_id)

        reservation.status = ReservationStatus.REJECTED
        # the reason is optional for the professor; the column must not be NULL
        reservation.rejection_reason = (reason or "").strip()
        self._mark_reviewed(reservation, user)
        await notify_request_rejected(self.session, reservation)
        return await self._save(reservation)

    async def cancel(
        self, user: User, reservation_id: uuid.UUID, accept_penalty: bool
    ) -> CancelResponse:
        """The owner cancels a reservation or a request. A PENDING request is
        cancelled at once; an APPROVED booking less than 24 h before its start
        needs `accept_penalty`, and then a one-week penalty is created."""
        # row lock: a cancel and an approval of the same row are serialized
        reservation = await self.session.get(
            Reservation, reservation_id, with_for_update=True
        )
        if reservation is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="Reservation not found"
            )
        if reservation.user_id != user.id:
            await self.session.rollback()  # release the lock
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Only the owner can cancel this reservation",
            )
        if reservation.status not in _CANCELLABLE:
            await self.session.rollback()
            raise _conflict("RESERVATION_NOT_CANCELLABLE")
        now = datetime.now(UTC)
        if reservation.start_at <= now:
            await self.session.rollback()
            raise _conflict("RESERVATION_ALREADY_STARTED")

        penalty = None
        late = reservation.start_at - now < LATE_CANCELLATION_WINDOW
        if reservation.status == ReservationStatus.APPROVED and late:
            today = now.astimezone(ZoneInfo(settings.TIMEZONE)).date()
            until = today + timedelta(days=PENALTY_DAYS)
            if not accept_penalty:
                await self.session.rollback()
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail={
                        "code": "LATE_CANCELLATION",
                        "message": "Rezervarea începe în mai puțin de 24 de ore. "
                        "Dacă o anulezi, nu vei mai putea face rezervări noi "
                        f"timp de o săptămână, până pe {until:%d.%m.%Y}.",
                        "penalty_until": until.isoformat(),
                    },
                )
            penalty = Penalty(
                user_id=user.id,
                reservation_id=reservation.id,
                reason=PENALTY_REASON,
                valid_from=today,
                valid_until=until,
            )
            self.session.add(penalty)

        reservation.status = ReservationStatus.CANCELLED
        reservation.cancelled_at = now
        # the professor who approved it learns that the slot is free again
        await notify_reservation_cancelled(self.session, reservation)
        await self.session.commit()
        await self.session.refresh(reservation)
        if penalty is not None:
            await self.session.refresh(penalty)
        return CancelResponse(
            reservation=ReservationResponse.model_validate(reservation),
            penalty=PenaltyResponse.model_validate(penalty) if penalty else None,
        )

    async def _get_pending_for_review(self, reservation_id: uuid.UUID) -> Reservation:
        # row lock: two professors reviewing the same request are serialized,
        # and the second one sees it is no longer PENDING
        reservation = await self.session.get(
            Reservation, reservation_id, with_for_update=True
        )
        if reservation is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="Reservation not found"
            )
        if reservation.status != ReservationStatus.PENDING:
            await self.session.rollback()  # release the lock
            raise _conflict("RESERVATION_NOT_PENDING")
        return reservation

    @staticmethod
    def _mark_reviewed(reservation: Reservation, user: User) -> None:
        reservation.reviewed_by = user.id
        reservation.reviewed_at = datetime.now(UTC)

    async def _save(self, reservation: Reservation) -> ReservationResponse:
        try:
            await self.session.commit()
        except DBAPIError as exc:
            await self.session.rollback()
            # the database is the only place that sees concurrent bookings,
            # so the overlap is detected here, not with a SELECT beforehand
            if is_booking_conflict(exc):
                raise _conflict("RESERVATION_OVERLAP") from exc
            raise

        await self.session.refresh(reservation)
        return ReservationResponse.model_validate(reservation)

    async def _by_id[ModelT: (User, Laboratory)](
        self, model: type[ModelT], ids: set[uuid.UUID]
    ) -> dict[uuid.UUID, ModelT]:
        if not ids:
            return {}
        rows = await self.session.scalars(select(model).where(model.id.in_(ids)))
        return {row.id: row for row in rows}

    @staticmethod
    def _require_professor(user: User) -> None:
        if user.role != UserRole.PROFESSOR:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Only professors can review reservation requests",
            )

    @staticmethod
    def _status_for(user: User) -> ReservationStatus:
        if user.role == UserRole.PROFESSOR:
            return ReservationStatus.APPROVED  # direct booking, no review
        if user.role == UserRole.STUDENT:
            return ReservationStatus.PENDING  # a request, reviewed by a professor
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only professors and students can book a laboratory",
        )

    async def _check_student_request(
        self, user: User, payload: ReservationCreate
    ) -> None:
        if payload.participants < MIN_STUDENT_PARTICIPANTS:
            raise _unprocessable(
                f"a student request needs at least {MIN_STUDENT_PARTICIPANTS} "
                "participants"
            )

        # a late cancellation blocks new requests while the penalty lasts
        today = datetime.now(ZoneInfo(settings.TIMEZONE)).date()
        if await self._active_penalty_until(user, today) is not None:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN, detail="ACTIVE_PENALTY"
            )

        # a PENDING row doesn't take the slot (the no-overlap constraint covers
        # APPROVED rows only), so check here that it is still free; approving
        # the request checks it again in the database
        taken = await self.session.scalar(
            select(Reservation.id)
            .where(
                Reservation.laboratory_id == payload.laboratory_id,
                Reservation.status == ReservationStatus.APPROVED,
                Reservation.start_at < payload.end_at,
                Reservation.end_at > payload.start_at,
            )
            .limit(1)
        )
        if taken is not None:
            raise _conflict("RESERVATION_OVERLAP")

    async def _active_penalty_until(self, user: User, today: date) -> date | None:
        return await self.session.scalar(
            select(Penalty.valid_until)
            .where(
                Penalty.user_id == user.id,
                Penalty.valid_from <= today,
                Penalty.valid_until >= today,
            )
            .order_by(Penalty.valid_until.desc())
            .limit(1)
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
