import uuid
from typing import Annotated

from fastapi import APIRouter, Query, status

from app.api.v1.auth.dependencies import CurrentUserDep
from app.utils.pagination import Page, PaginationDep

from .schemas import LaboratoryCreate, LaboratoryResponse, LaboratoryUpdate
from .service import LaboratoriesServiceDep

laboratories_router = APIRouter(prefix="/laboratories", tags=["Laboratories"])

# TODO: create, update and delete are for ADMIN only -> check
# current_user.user.role == UserRole.ADMIN (403 otherwise)


@laboratories_router.get(
    "", status_code=status.HTTP_200_OK, response_model=Page[LaboratoryResponse]
)
async def list_laboratories(
    _current_user: CurrentUserDep,
    service: LaboratoriesServiceDep,
    pagination: PaginationDep,
    search: Annotated[
        str | None, Query(description="Case-insensitive match on code or name")
    ] = None,
):
    return await service.list_laboratories(pagination, search)


@laboratories_router.get(
    "/{laboratory_id}",
    status_code=status.HTTP_200_OK,
    response_model=LaboratoryResponse,
)
async def get_laboratory(
    laboratory_id: uuid.UUID,
    _current_user: CurrentUserDep,
    service: LaboratoriesServiceDep,
):
    return await service.get_laboratory(laboratory_id)


@laboratories_router.post(
    "", status_code=status.HTTP_201_CREATED, response_model=LaboratoryResponse
)
async def create_laboratory(
    payload: LaboratoryCreate,
    _current_user: CurrentUserDep,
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
    _current_user: CurrentUserDep,
    service: LaboratoriesServiceDep,
):
    return await service.update_laboratory(laboratory_id, payload)


@laboratories_router.delete("/{laboratory_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_laboratory(
    laboratory_id: uuid.UUID,
    _current_user: CurrentUserDep,
    service: LaboratoriesServiceDep,
):
    await service.deactivate_laboratory(laboratory_id)
