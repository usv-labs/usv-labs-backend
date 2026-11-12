import uuid
from typing import Annotated

from fastapi import Depends, HTTPException, status
from sqlalchemy import or_, select
from sqlalchemy.exc import IntegrityError

from app.database.db import SessionDep
from app.database.models.laboratory import Laboratory
from app.utils.pagination import Page, PaginationParams, paginate
from app.utils.sql import escape_like

from .schemas import LaboratoryCreate, LaboratoryResponse, LaboratoryUpdate

_CODE_CONFLICT = HTTPException(
    status_code=status.HTTP_409_CONFLICT, detail="Laboratory code already exists"
)


class LaboratoriesService:
    def __init__(self, session: SessionDep):
        self.session = session

    async def list_laboratories(
        self, params: PaginationParams, search: str | None
    ) -> Page[LaboratoryResponse]:
        statement = (
            select(Laboratory)
            .where(Laboratory.is_active.is_(True))
            .order_by(Laboratory.code)
        )

        if search:
            pattern = f"%{escape_like(search)}%"
            statement = statement.where(
                or_(
                    Laboratory.code.ilike(pattern, escape="\\"),
                    Laboratory.name.ilike(pattern, escape="\\"),
                )
            )

        laboratories, total = await paginate(self.session, statement, params)
        return Page.create(
            [LaboratoryResponse.model_validate(lab) for lab in laboratories],
            total,
            params,
        )

    async def get_laboratory(self, laboratory_id: uuid.UUID) -> LaboratoryResponse:
        laboratory = await self._get_active(laboratory_id)
        return LaboratoryResponse.model_validate(laboratory)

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
