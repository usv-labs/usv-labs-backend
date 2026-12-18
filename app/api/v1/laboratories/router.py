import uuid
from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.api.v1.auth.dependencies import CurrentUser, CurrentUserDep
from app.core.enums import UserRole
from app.utils.pagination import Page, PaginationDep

from .schemas import (
    LaboratoryCreate,
    LaboratoryDetailResponse,
    LaboratoryResponse,
    LaboratoryUpdate,
    TimeSlotResponse,
)
from .service import LaboratoriesServiceDep

laboratories_router = APIRouter(prefix="/laboratories", tags=["Laboratories"])


def require_admin(current_user: CurrentUserDep) -> CurrentUser:
    if current_user.user.role != UserRole.ADMIN:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="Admin role required"
        )
    return current_user


AdminUserDep = Annotated[CurrentUser, Depends(require_admin)]


@laboratories_router.get(
    "", status_code=status.HTTP_200_OK, response_model=Page[LaboratoryResponse]
)
async def list_laboratories(
    _current_user: CurrentUserDep,
    service: LaboratoriesServiceDep,
    pagination: PaginationDep,
    search: Annotated[
        str | None,
        Query(
            description="Match on code, name or building; tolerant to typos and "
            "missing diacritics on code and name"
        ),
    ] = None,
    min_capacity: Annotated[
        int | None, Query(ge=1, le=32767, description="At least this many seats")
    ] = None,
    equipment_id: Annotated[
        list[uuid.UUID] | None,
        Query(
            max_length=50,
            description="Repeat for several (?equipment_id=a&equipment_id=b); "
            "the laboratory must have all of them",
        ),
    ] = None,
):
    return await service.list_laboratories(
        pagination, search, min_capacity, equipment_id
    )


@laboratories_router.get(
    "/{laboratory_id}",
    status_code=status.HTTP_200_OK,
    response_model=LaboratoryDetailResponse,
    responses={404: {"description": "Laboratory not found or inactive"}},
)
async def get_laboratory(
    laboratory_id: uuid.UUID,
    _current_user: CurrentUserDep,
    service: LaboratoriesServiceDep,
):
    return await service.get_laboratory(laboratory_id)


@laboratories_router.get(
    "/{laboratory_id}/availability",
    status_code=status.HTTP_200_OK,
    response_model=list[TimeSlotResponse],
    summary="30-minute slots of a laboratory between two dates",
)
async def get_laboratory_availability(
    laboratory_id: uuid.UUID,
    date_from: Annotated[date, Query(alias="from", description="First day")],
    date_to: Annotated[
        date, Query(alias="to", description="Last day, inclusive (max 31 days)")
    ],
    _current_user: CurrentUserDep,
    service: LaboratoriesServiceDep,
):
    return await service.get_availability(laboratory_id, date_from, date_to)


@laboratories_router.post(
    "", status_code=status.HTTP_201_CREATED, response_model=LaboratoryResponse
)
async def create_laboratory(
    payload: LaboratoryCreate,
    _admin: AdminUserDep,
    service: LaboratoriesServiceDep,
):
    return await service.create_laboratory(payload)


@laboratories_router.patch(
    "/{laboratory_id}",
    status_code=status.HTTP_200_OK,
    response_model=LaboratoryResponse,
)
async def update_laboratory(
    laboratory_id: uuid.UUID,
    payload: LaboratoryUpdate,
    _admin: AdminUserDep,
    service: LaboratoriesServiceDep,
):
    return await service.update_laboratory(laboratory_id, payload)


@laboratories_router.delete("/{laboratory_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_laboratory(
    laboratory_id: uuid.UUID,
    _admin: AdminUserDep,
    service: LaboratoriesServiceDep,
):
    await service.deactivate_laboratory(laboratory_id)
