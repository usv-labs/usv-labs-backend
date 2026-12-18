from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict

from app.core.enums import NotificationType
from app.utils.pagination import Page


class NotificationResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    type: NotificationType
    message: str
    # the reservation it is about; None once that reservation is deleted
    reservation_id: UUID | None
    is_read: bool
    created_at: datetime


class NotificationPage(Page[NotificationResponse]):
    """GET /notifications: a page (unread first, newest first) plus the number
    of unread notifications, for the badge on the bell."""

    unread_count: int
