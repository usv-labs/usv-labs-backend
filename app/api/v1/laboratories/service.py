import uuid
from datetime import date
from typing import Annotated
from zoneinfo import ZoneInfo

from fastapi import Depends, HTTPException, status
from sqlalchemy import ColumnElement, func, literal, or_, select
from sqlalchemy.exc import IntegrityError

from app.core.enums import ReservationStatus
from app.core.settings import settings
from app.database.db import SessionDep
from app.database.models.laboratory import (
    Equipment,
    Laboratory,
    LaboratoryEquipment,
)
from app.database.models.reservation import Reservation
from app.utils.pagination import Page, PaginationParams, paginate
from app.utils.sql import escape_like

from .availability import MAX_RANGE_DAYS, Booking, build_slots, day_bounds
from .schemas import (
    LaboratoryCreate,
    LaboratoryDetailResponse,
    LaboratoryEquipmentResponse,
    LaboratoryResponse,
    LaboratoryUpdate,
    TimeSlotResponse,
)

_CODE_CONFLICT = HTTPException(
    status_code=status.HTTP_409_CONFLICT, detail="Laboratory code already exists"
)

FUZZY_MIN_LENGTH = 3
FUZZY_THRESHOLD = 0.45


def _normalized(value: ColumnElement[str]) -> ColumnElement[str]:
    return func.unaccent(func.lower(value))


def _similarity(search: str) -> ColumnElement[float]:
    """How well `search` matches a word run in the name or code (0-1), ignoring
    case and diacritics, via pg_trgm's word_similarity."""
    query = _normalized(literal(search.strip()))
    return func.greatest(
        func.word_similarity(query, _normalized(Laboratory.name)),
        func.word_similarity(query, _normalized(Laboratory.code)),
    )


class LaboratoriesService:
    def __init__(self, session: SessionDep):
        self.session = session

    async def list_laboratories(
        self,
        params: PaginationParams,
        search: str | None,
        min_capacity: int | None = None,
        equipment_ids: list[uuid.UUID] | None = None,
    ) -> Page[LaboratoryResponse]:
        statement = (
            select(Laboratory)
            .where(Laboratory.is_active.is_(True))
            .order_by(Laboratory.code)
        )

        if search:
            pattern = f"%{escape_like(search)}%"
            matches = or_(
                Laboratory.code.ilike(pattern, escape="\\"),
                Laboratory.name.ilike(pattern, escape="\\"),
                # the building only matches literally: "Corp C" and "Corp D" are
                # too similar for a fuzzy match to tell them apart
                Laboratory.building.ilike(pattern, escape="\\"),
            )
            # at 1-2 letters similarity is noise, so short searches stay ILIKE-only
            if len(search.strip()) >= FUZZY_MIN_LENGTH:
                score = _similarity(search)
                matches = or_(matches, score >= FUZZY_THRESHOLD)
                statement = statement.order_by(None).order_by(
                    score.desc(), Laboratory.code
                )
            statement = statement.where(matches)

        if min_capacity is not None:
            statement = statement.where(Laboratory.capacity >= min_capacity)

        if equipment_ids:
            wanted = set(equipment_ids)
            # labs that have every requested equipment
            having_all = (
                select(LaboratoryEquipment.laboratory_id)
                .where(LaboratoryEquipment.equipment_id.in_(wanted))
                .group_by(LaboratoryEquipment.laboratory_id)
                .having(func.count(LaboratoryEquipment.equipment_id) == len(wanted))
            )
            statement = statement.where(Laboratory.id.in_(having_all))

        laboratories, total = await paginate(self.session, statement, params)
        return Page.create(
            [LaboratoryResponse.model_validate(lab) for lab in laboratories],
            total,
            params,
        )

    async def get_laboratory(
        self, laboratory_id: uuid.UUID
    ) -> LaboratoryDetailResponse:
        laboratory = await self._get_active(laboratory_id)
        rows = await self.session.execute(
            select(Equipment, LaboratoryEquipment.quantity)
            .join(LaboratoryEquipment, LaboratoryEquipment.equipment_id == Equipment.id)
            .where(LaboratoryEquipment.laboratory_id == laboratory.id)
            # by name, so the list keeps its order when a quantity changes
            .order_by(Equipment.name)
        )
        equipment = [
            LaboratoryEquipmentResponse(
                id=item.id,
                name=item.name,
                description=item.description,
                quantity=quantity,
            )
            for item, quantity in rows
        ]
        return LaboratoryDetailResponse(
            **LaboratoryResponse.model_validate(laboratory).model_dump(),
            equipment=equipment,
        )

    async def get_availability(
        self, laboratory_id: uuid.UUID, date_from: date, date_to: date
    ) -> list[TimeSlotResponse]:
        if date_to < date_from:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="'to' must be on or after 'from'",
            )
        if (date_to - date_from).days >= MAX_RANGE_DAYS:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Date range can be at most {MAX_RANGE_DAYS} days",
            )

        laboratory = await self._get_active(laboratory_id)
        tz = ZoneInfo(settings.TIMEZONE)
        range_start, range_end = day_bounds(date_from, date_to, tz)

        rows = await self.session.execute(
            select(
                Reservation.id,
                Reservation.start_at,
                Reservation.end_at,
                Reservation.status,
            ).where(
                Reservation.laboratory_id == laboratory.id,
                Reservation.status.in_(
                    (
                        ReservationStatus.APPROVED,
                        ReservationStatus.COMPLETED,
                        ReservationStatus.PENDING,
                    )
                ),
                Reservation.start_at < range_end,
                Reservation.end_at > range_start,
            )
        )
        bookings = [Booking(*row) for row in rows]

        return build_slots(
            date_from,
            date_to,
            laboratory.open_time,
            laboratory.close_time,
            tz,
            bookings,
        )

    async def create_laboratory(self, payload: LaboratoryCreate) -> LaboratoryResponse:
        laboratory = Laboratory(**payload.model_dump())
        self.session.add(laboratory)
        await self._commit()
        await self.session.refresh(laboratory)
        return LaboratoryResponse.model_validate(laboratory)

    async def update_laboratory(
        self, laboratory_id: uuid.UUID, payload: LaboratoryUpdate
    ) -> LaboratoryResponse:
        laboratory = await self._get_active(laboratory_id)

        for field, value in payload.model_dump(exclude_unset=True).items():
            setattr(laboratory, field, value)

        # only one of the two hours may have been sent: check against the stored one
        if laboratory.close_time <= laboratory.open_time:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="close_time must be after open_time",
            )

        await self._commit()
        await self.session.refresh(laboratory)
        return LaboratoryResponse.model_validate(laboratory)

    async def deactivate_laboratory(self, laboratory_id: uuid.UUID) -> None:
        laboratory = await self._get_active(laboratory_id)
        laboratory.is_active = False
        await self.session.commit()

    async def _get_active(self, laboratory_id: uuid.UUID) -> Laboratory:
        laboratory = await self.session.get(Laboratory, laboratory_id)
        if laboratory is None or not laboratory.is_active:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="Laboratory not found"
            )
        return laboratory

    async def _commit(self) -> None:
        # the schemas already enforce the check constraints, so the only
        # IntegrityError left on insert/update is the unique `code`
        try:
            await self.session.commit()
        except IntegrityError as exc:
            await self.session.rollback()
            raise _CODE_CONFLICT from exc


def get_laboratories_service(session: SessionDep) -> LaboratoriesService:
    return LaboratoriesService(session)


LaboratoriesServiceDep = Annotated[
    LaboratoriesService, Depends(get_laboratories_service)
]
