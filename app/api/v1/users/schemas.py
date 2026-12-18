from datetime import datetime
from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, ConfigDict, StringConstraints, field_validator

from app.core.enums import NotificationType, UserRole


class UserResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    username: str
    email: str
    display_name: str | None
    role: UserRole
    created_at: datetime


DisplayName = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)
]


class UserUpdate(BaseModel):
    """PATCH /users/me: only the display name can be changed."""

    model_config = ConfigDict(extra="forbid")

    display_name: DisplayName


class NotificationPreferenceItem(BaseModel):
    """Whether in-app notifications of one type are on."""

    type: NotificationType
    enabled: bool


class NotificationPreferencesUpdate(BaseModel):
    """PUT /users/me/notification-preferences: the whole state. A type left
    out goes back to its default (on)."""

    preferences: list[NotificationPreferenceItem]

    @field_validator("preferences")
    @classmethod
    def types_are_unique(
        cls, items: list[NotificationPreferenceItem]
    ) -> list[NotificationPreferenceItem]:
        if len({item.type for item in items}) != len(items):
            raise ValueError("each notification type may appear only once")
        return items
