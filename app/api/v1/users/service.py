import uuid
from datetime import UTC, datetime
from typing import Annotated

from fastapi import Depends, HTTPException, status
from sqlalchemy import or_, select, update

from app.core.enums import NotificationType
from app.database.db import SessionDep
from app.database.models.notification import NotificationPreference
from app.database.models.session import UserSession
from app.database.models.user import User
from app.utils.pagination import Page, PaginationParams, paginate
from app.utils.sql import escape_like

from .schemas import (
    NotificationPreferenceItem,
    NotificationPreferencesUpdate,
    UserResponse,
    UserUpdate,
)


class UsersService:
    def __init__(self, session: SessionDep):
        self.session = session

    async def list_users(
        self, params: PaginationParams, search: str | None
    ) -> Page[UserResponse]:
        statement = select(User).where(User.is_active.is_(True)).order_by(User.username)

        if search:
            pattern = f"%{escape_like(search)}%"
            statement = statement.where(
                or_(
                    User.username.ilike(pattern, escape="\\"),
                    User.email.ilike(pattern, escape="\\"),
                    User.display_name.ilike(pattern, escape="\\"),
                )
            )

        users, total = await paginate(self.session, statement, params)
        return Page.create(
            [UserResponse.model_validate(user) for user in users], total, params
        )

    async def get_user(self, user_id: uuid.UUID) -> UserResponse:
        user = await self.session.get(User, user_id)
        if user is None or not user.is_active:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="User not found"
            )
        return UserResponse.model_validate(user)

    async def update_me(self, user: User, payload: UserUpdate) -> UserResponse:
        user.display_name = payload.display_name
        await self.session.commit()
        await self.session.refresh(user)
        return UserResponse.model_validate(user)

    async def get_notification_preferences(
        self, user: User
    ) -> list[NotificationPreferenceItem]:
        """Every notification type, on unless the user turned it off."""
        rows = await self.session.scalars(
            select(NotificationPreference).where(
                NotificationPreference.user_id == user.id
            )
        )
        stored = {row.type: row.in_app for row in rows}
        return [
            NotificationPreferenceItem(type=type_, enabled=stored.get(type_, True))
            for type_ in NotificationType
        ]

    async def set_notification_preferences(
        self, user: User, payload: NotificationPreferencesUpdate
    ) -> list[NotificationPreferenceItem]:
        wanted = {item.type: item.enabled for item in payload.preferences}
        rows = await self.session.scalars(
            select(NotificationPreference).where(
                NotificationPreference.user_id == user.id
            )
        )
        existing = {row.type: row for row in rows}
        for type_ in NotificationType:
            enabled = wanted.get(type_, True)  # left out → back to the default
            row = existing.get(type_)
            if row is None:
                # only "off" needs a row: no row means on
                if not enabled:
                    self.session.add(
                        NotificationPreference(
                            user_id=user.id, type=type_, in_app=False
                        )
                    )
            else:
                row.in_app = enabled
        await self.session.commit()
        return await self.get_notification_preferences(user)

    async def deactivate_self(self, user: User) -> None:
        user.is_active = False
        await self.session.execute(
            update(UserSession)
            .where(UserSession.user_id == user.id, UserSession.revoked_at.is_(None))
            .values(revoked_at=datetime.now(UTC))
        )
        await self.session.commit()


def get_users_service(session: SessionDep) -> UsersService:
    return UsersService(session)


UsersServiceDep = Annotated[UsersService, Depends(get_users_service)]
