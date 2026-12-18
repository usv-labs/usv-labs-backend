import uuid

from fastapi import APIRouter, status

from app.api.v1.auth.dependencies import CurrentUserDep
from app.utils.pagination import PaginationDep

from .schemas import NotificationPage, NotificationResponse
from .service import NotificationsServiceDep

notifications_router = APIRouter(prefix="/notifications", tags=["Notifications"])


@notifications_router.get(
    "", status_code=status.HTTP_200_OK, response_model=NotificationPage
)
async def list_notifications(
    current_user: CurrentUserDep,
    service: NotificationsServiceDep,
    pagination: PaginationDep,
):
    """Your notifications: unread first, newest first, with the unread count."""
    return await service.list_mine(current_user.user, pagination)


# declared before /{notification_id}/read so "read-all" is never taken for an id
@notifications_router.post("/read-all", status_code=status.HTTP_204_NO_CONTENT)
async def mark_all_notifications_read(
    current_user: CurrentUserDep,
    service: NotificationsServiceDep,
):
    """Mark all your notifications as read."""
    await service.mark_all_read(current_user.user)


@notifications_router.post(
    "/{notification_id}/read",
    status_code=status.HTTP_200_OK,
    response_model=NotificationResponse,
    responses={404: {"description": "Notification not found (or not yours)"}},
)
async def mark_notification_read(
    notification_id: uuid.UUID,
    current_user: CurrentUserDep,
    service: NotificationsServiceDep,
):
    """Mark one of your notifications as read (again is fine)."""
    return await service.mark_read(current_user.user, notification_id)
