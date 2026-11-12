import uuid
from datetime import UTC, datetime
from typing import Annotated

from fastapi import Depends, HTTPException, status
from sqlalchemy import or_, select, update

from app.database.db import SessionDep
from app.database.models.session import UserSession
from app.database.models.user import User
from app.utils.pagination import Page, PaginationParams, paginate
from app.utils.sql import escape_like

from .schemas import UserResponse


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
