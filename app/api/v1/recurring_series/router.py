import uuid

from fastapi import APIRouter, status

from app.api.v1.auth.dependencies import CurrentUserDep

from .schemas import RecurringSeriesCreate, RecurringSeriesResponse
from .service import RecurringSeriesServiceDep

recurring_series_router = APIRouter(
    prefix="/recurring-series", tags=["Recurring series"]
)

_PROFESSORS_ONLY = {403: {"description": "Only professors have recurring series"}}


@recurring_series_router.get(
    "",
    status_code=status.HTTP_200_OK,
    response_model=list[RecurringSeriesResponse],
    responses=_PROFESSORS_ONLY,
)
async def list_recurring_series(
    current_user: CurrentUserDep, service: RecurringSeriesServiceDep
):
    """The current professor's weekly series, the latest first."""
    return await service.list_mine(current_user.user)


@recurring_series_router.post(
    "",
    status_code=status.HTTP_201_CREATED,
    response_model=RecurringSeriesResponse,
    responses={
        **_PROFESSORS_ONLY,
        404: {"description": "Laboratory not found or inactive"},
        409: {
            "description": "`SERIES_OVERLAP: 2027-01-12, 2027-01-19`: those weeks "
            "are already booked, nothing was created; `RESERVATION_OVERLAP`: a "
            "week was booked meanwhile"
        },
        422: {
            "description": "Misaligned or out-of-hours times, over capacity, more "
            "than 26 weeks, no matching day, or a first occurrence in the past"
        },
    },
)
async def create_recurring_series(
    payload: RecurringSeriesCreate,
    current_user: CurrentUserDep,
    service: RecurringSeriesServiceDep,
):
    """Book a laboratory on the same day and hours every week until `end_date`.

    Creates one `APPROVED` reservation per week, linked by the series id. If any
    week is already booked, nothing is created.
    """
    return await service.create(current_user.user, payload)


@recurring_series_router.delete(
    "/{series_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    responses={
        403: {"description": "Only the professor who created the series"},
        404: {"description": "Series not found"},
    },
)
async def cancel_recurring_series(
    series_id: uuid.UUID,
    current_user: CurrentUserDep,
    service: RecurringSeriesServiceDep,
) -> None:
    """Cancel the series: its future reservations become `CANCELLED`."""
    await service.cancel(current_user.user, series_id)
