import uuid
from typing import Annotated

from fastapi import Depends, HTTPException, status

from app.database.db import SessionDep
from app.utils.pagination import Page, PaginationParams

from .schemas import LaboratoryCreate, LaboratoryResponse, LaboratoryUpdate


def _not_implemented() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_501_NOT_IMPLEMENTED, detail="Not implemented yet"
    )


class LaboratoriesService:
    """CRUD for laboratories. Follow app/api/v1/users/service.py as the reference."""

    def __init__(self, session: SessionDep):
        self.session = session

    async def list_laboratories(
        self, params: PaginationParams, search: str | None
    ) -> Page[LaboratoryResponse]:
        # TODO: select active labs ordered by code, optional ilike search on
        # code / name (use escape_like), then paginate(...) + Page.create(...)
        raise _not_implemented()

    async def get_laboratory(self, laboratory_id: uuid.UUID) -> LaboratoryResponse:
        # TODO: session.get(Laboratory, id); 404 if missing or inactive
        raise _not_implemented()

    async def create_laboratory(self, payload: LaboratoryCreate) -> LaboratoryResponse:
        # TODO: insert; 409 Conflict if the code already exists (unique constraint)
        raise _not_implemented()

    async def update_laboratory(
        self, laboratory_id: uuid.UUID, payload: LaboratoryUpdate
    ) -> LaboratoryResponse:
        # TODO: 404 if missing; apply payload.model_dump(exclude_unset=True)
        raise _not_implemented()

    async def deactivate_laboratory(self, laboratory_id: uuid.UUID) -> None:
        # TODO: soft delete -> is_active = False (keeps reservation history)
        raise _not_implemented()


def get_laboratories_service(session: SessionDep) -> LaboratoriesService:
    return LaboratoriesService(session)


LaboratoriesServiceDep = Annotated[
    LaboratoriesService, Depends(get_laboratories_service)
]
