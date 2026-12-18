import uuid
from typing import Annotated

from fastapi import Depends, HTTPException, status
from sqlalchemy import func, select, update

from app.database.db import SessionDep
from app.database.models.notification import Notification
from app.database.models.user import User
from app.utils.pagination import Page, PaginationParams, paginate

from .schemas import NotificationPage, NotificationResponse


class NotificationsService:
    def __init__(self, session: SessionDep):
        self.session = session

    async def list_mine(self, user: User, params: PaginationParams) -> NotificationPage:
        statement = (
            select(Notification)
            .where(Notification.user_id == user.id)
            # unread first, then newest first; id keeps the order stable
            .order_by(
                Notification.is_read,
                Notification.created_at.desc(),
                Notification.id,
            )
        )
        notifications, total = await paginate(self.session, statement, params)
        unread = await self.session.scalar(
            select(func.count()).where(
                Notification.user_id == user.id, Notification.is_read.is_(False)
            )
        )
        page = Page[NotificationResponse].create(
            [NotificationResponse.model_validate(n) for n in notifications],
            total,
            params,
        )
        return NotificationPage(**dict(page), unread_count=unread or 0)

    async def mark_read(
        self, user: User, notification_id: uuid.UUID
    ) -> NotificationResponse:
        notification = await self.session.get(Notification, notification_id)
        # someone else's notification is "not found", not "forbidden": its
        # existence is not revealed
        if notification is None or notification.user_id != user.id:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Notification not found",
            )
        if not notification.is_read:
            notification.is_read = True
            await self.session.commit()
            await self.session.refresh(notification)
        return NotificationResponse.model_validate(notification)

    async def mark_all_read(self, user: User) -> None:
        await self.session.execute(
            update(Notification)
            .where(Notification.user_id == user.id, Notification.is_read.is_(False))
            .values(is_read=True)
        )
        await self.session.commit()


NotificationsServiceDep = Annotated[NotificationsService, Depends(NotificationsService)]
