import uuid
from typing import Annotated

from fastapi import APIRouter, Query, status

from app.api.v1.auth.dependencies import CurrentUserDep
from app.utils.pagination import Page, PaginationDep

from .schemas import (
    NotificationPreferenceItem,
    NotificationPreferencesUpdate,
    UserResponse,
    UserUpdate,
)
from .service import UsersServiceDep

users_router = APIRouter(prefix="/users", tags=["Users"])


@users_router.get("", status_code=status.HTTP_200_OK, response_model=Page[UserResponse])
async def list_users(
    _current_user: CurrentUserDep,
    users_service: UsersServiceDep,
    pagination: PaginationDep,
    search: Annotated[
        str | None,
        Query(description="Case-insensitive match on username, email or display name"),
    ] = None,
):
    return await users_service.list_users(pagination, search)


@users_router.get("/me", status_code=status.HTTP_200_OK, response_model=UserResponse)
async def get_me(current_user: CurrentUserDep):
    return UserResponse.model_validate(current_user.user)


@users_router.patch("/me", status_code=status.HTTP_200_OK, response_model=UserResponse)
async def update_me(
    payload: UserUpdate,
    current_user: CurrentUserDep,
    users_service: UsersServiceDep,
):
    """Change your display name (the only editable field)."""
    return await users_service.update_me(current_user.user, payload)


@users_router.get(
    "/me/notification-preferences",
    status_code=status.HTTP_200_OK,
    response_model=list[NotificationPreferenceItem],
)
async def get_my_notification_preferences(
    current_user: CurrentUserDep, users_service: UsersServiceDep
):
    """Every notification type and whether its in-app notifications are on."""
    return await users_service.get_notification_preferences(current_user.user)


@users_router.put(
    "/me/notification-preferences",
    status_code=status.HTTP_200_OK,
    response_model=list[NotificationPreferenceItem],
)
async def set_my_notification_preferences(
    payload: NotificationPreferencesUpdate,
    current_user: CurrentUserDep,
    users_service: UsersServiceDep,
):
    """Replace your preferences; a type left out goes back to on."""
    return await users_service.set_notification_preferences(current_user.user, payload)


@users_router.get(
    "/{user_id}", status_code=status.HTTP_200_OK, response_model=UserResponse
)
async def get_user(
    user_id: uuid.UUID, _current_user: CurrentUserDep, users_service: UsersServiceDep
):
    return await users_service.get_user(user_id)


@users_router.delete("/me", status_code=status.HTTP_204_NO_CONTENT)
async def delete_me(current_user: CurrentUserDep, users_service: UsersServiceDep):
    await users_service.deactivate_self(current_user.user)
