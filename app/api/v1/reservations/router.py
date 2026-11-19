import uuid
from typing import Annotated

from fastapi import APIRouter, Body, Query, status

from app.api.v1.auth.dependencies import CurrentUserDep
from app.core.enums import ReservationStatus
from app.utils.pagination import Page, PaginationDep

from .schemas import (
    RejectRequest,
    ReservationCreate,
    ReservationResponse,
    ReservationReviewItem,
    ReservationScope,
)
from .service import ReservationsServiceDep

reservations_router = APIRouter(prefix="/reservations", tags=["Reservations"])

_REVIEW_ERRORS = {
    403: {"description": "Only professors review requests"},
    404: {"description": "Reservation not found"},
    409: {
        "description": "`RESERVATION_NOT_PENDING`: already approved, rejected or "
        "cancelled (e.g. by another professor); `RESERVATION_OVERLAP`: the slot "
        "was booked meanwhile; `RESERVATION_ALREADY_STARTED`"
    },
}


@reservations_router.get(
    "",
    status_code=status.HTTP_200_OK,
    response_model=Page[ReservationReviewItem],
    responses={403: {"description": "Only professors review requests"}},
)
async def list_reservations(
    scope: Annotated[
        ReservationScope,
        Query(description="`toReview`: upcoming requests from every student"),
    ],
    current_user: CurrentUserDep,
    service: ReservationsServiceDep,
    pagination: PaginationDep,
    reservation_status: Annotated[
        ReservationStatus, Query(alias="status")
    ] = ReservationStatus.PENDING,
):
    """Requests a professor can review (any professor sees all of them)."""
    return await service.list_to_review(
        current_user.user, pagination, reservation_status
    )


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


@reservations_router.post(
    "/{reservation_id}/approve",
    status_code=status.HTTP_200_OK,
    response_model=ReservationResponse,
    responses=_REVIEW_ERRORS,
)
async def approve_reservation(
    reservation_id: uuid.UUID,
    current_user: CurrentUserDep,
    service: ReservationsServiceDep,
):
    """Approve a PENDING request; the slot is checked again for overlaps."""
    return await service.approve(current_user.user, reservation_id)


@reservations_router.post(
    "/{reservation_id}/reject",
    status_code=status.HTTP_200_OK,
    response_model=ReservationResponse,
    responses=_REVIEW_ERRORS,
)
async def reject_reservation(
    reservation_id: uuid.UUID,
    current_user: CurrentUserDep,
    service: ReservationsServiceDep,
    payload: Annotated[RejectRequest | None, Body()] = None,
):
    """Reject a PENDING request, with an optional reason for the student."""
    reason = payload.reason if payload else None
    return await service.reject(current_user.user, reservation_id, reason)
