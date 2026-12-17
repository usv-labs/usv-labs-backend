import uuid
from typing import Annotated

from fastapi import APIRouter, Body, Query, status

from app.api.v1.auth.dependencies import CurrentUserDep
from app.core.enums import ReservationStatus
from app.utils.pagination import Page, PaginationDep

from .schemas import (
    CancelRequest,
    CancelResponse,
    RejectRequest,
    ReservationCreate,
    ReservationPeriod,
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
        Query(
            description="`toReview`: upcoming requests from every student "
            "(professors); `mine`: the current user's own reservations"
        ),
    ],
    current_user: CurrentUserDep,
    service: ReservationsServiceDep,
    pagination: PaginationDep,
    reservation_status: Annotated[
        ReservationStatus | None,
        Query(alias="status", description="`toReview` only; default PENDING"),
    ] = None,
    period: Annotated[
        ReservationPeriod,
        Query(
            description="`mine` only: `upcoming` (pending and not started yet, or "
            "approved / rejected and not over yet) or `past` (everything else; "
            "an unanswered request whose slot has started comes back as EXPIRED)"
        ),
    ] = ReservationPeriod.UPCOMING,
):
    """Requests to review (any professor sees all of them) or your own."""
    if scope == ReservationScope.MINE:
        return await service.list_mine(current_user.user, pagination, period)
    return await service.list_to_review(
        current_user.user, pagination, reservation_status or ReservationStatus.PENDING
    )


@reservations_router.post(
    "",
    status_code=status.HTTP_201_CREATED,
    response_model=ReservationResponse,
    responses={
        403: {
            "description": "Not allowed for this role, or `ACTIVE_PENALTY`: the "
            "student cancelled late and can't send requests for now"
        },
        404: {"description": "Laboratory not found or inactive"},
        409: {"description": "`RESERVATION_OVERLAP`: the slot is already booked"},
        422: {
            "description": "Misaligned, out-of-hours or invalid interval; "
            "a student request with fewer than 2 participants"
        },
    },
)
async def create_reservation(
    payload: ReservationCreate,
    current_user: CurrentUserDep,
    service: ReservationsServiceDep,
):
    """Book a laboratory.

    - **Professor:** a direct booking, created as `APPROVED`.
    - **Student:** a request, created as `PENDING` until a professor reviews it;
      it doesn't take the slot, so other requests for it are still accepted.
    """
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


@reservations_router.post(
    "/{reservation_id}/cancel",
    status_code=status.HTTP_200_OK,
    response_model=CancelResponse,
    responses={
        403: {"description": "Only the owner can cancel the reservation"},
        404: {"description": "Reservation not found"},
        409: {
            "description": "`LATE_CANCELLATION` (detail is an object with `code`, "
            "`message` and `penalty_until`): an approved booking starts in less "
            "than 24 h, send `accept_penalty: true` to cancel it anyway; "
            "`RESERVATION_ALREADY_STARTED`; `RESERVATION_NOT_CANCELLABLE`: "
            "already cancelled, rejected, expired or completed"
        },
    },
)
async def cancel_reservation(
    reservation_id: uuid.UUID,
    current_user: CurrentUserDep,
    service: ReservationsServiceDep,
    payload: Annotated[CancelRequest | None, Body()] = None,
):
    """Cancel your own reservation or request.

    - A **PENDING** request is cancelled at once.
    - An **APPROVED** booking at least 24 h ahead is cancelled with no penalty.
    - Less than 24 h ahead: `409 LATE_CANCELLATION` first; with
      `accept_penalty: true` it is cancelled and new bookings are blocked
      for a week (`penalty` in the response).
    - Only this occurrence of a recurring series is cancelled.
    """
    accept_penalty = payload.accept_penalty if payload else False
    return await service.cancel(current_user.user, reservation_id, accept_penalty)
