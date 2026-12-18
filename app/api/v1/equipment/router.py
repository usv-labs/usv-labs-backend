from fastapi import APIRouter, status

from app.api.v1.auth.dependencies import CurrentUserDep

from .schemas import EquipmentResponse
from .service import EquipmentServiceDep

equipment_router = APIRouter(prefix="/equipment", tags=["Equipment"])


@equipment_router.get(
    "",
    status_code=status.HTTP_200_OK,
    response_model=list[EquipmentResponse],
    summary="The equipment catalog, sorted by name (options of the labs filter)",
)
async def list_equipment(
    _current_user: CurrentUserDep,
    service: EquipmentServiceDep,
):
    return await service.list_equipment()
