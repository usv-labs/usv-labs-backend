from fastapi import APIRouter, status

from app.api.v1.auth.dependencies import CurrentUserDep

from .schemas import ReservationCreate, ReservationResponse
from .service import ReservationsServiceDep

reservations_router = APIRouter(prefix="/reservations", tags=["Reservations"])


@reservations_router.post(
    "",
    status_code=status.HTTP_201_CREATED,
    response_model=ReservationResponse,
    responses={
        403: {"description": "Not allowed for this role"},
        404: {"description": "Laboratory not found or inactive"},
        409: {"description": "`RESERVATION_OVERLAP`: the slot is already booked"},
        422: {"description": "Misaligned, out-of-hours or invalid interval"},
    },
)
async def create_reservation(
    payload: ReservationCreate,
    current_user: CurrentUserDep,
    service: ReservationsServiceDep,
):
    """A professor books a laboratory directly: the reservation is APPROVED."""
    return await service.create_reservation(current_user.user, payload)
