from __future__ import annotations

from sqlalchemy.orm import Mapped, mapped_column

from app.core.enums import UserRole
from app.database.db import Base
from app.database.models._types import user_role


class User(Base):
    __tablename__ = "users"

    username: Mapped[str] = mapped_column(nullable=False, unique=True, index=True)
    email: Mapped[str] = mapped_column(unique=True, nullable=False, index=True)
    display_name: Mapped[str | None] = mapped_column(nullable=True)
    hashed_password: Mapped[str | None] = mapped_column(nullable=True)
    role: Mapped[UserRole] = mapped_column(
        user_role, default=UserRole.STUDENT, server_default=UserRole.STUDENT.value
    )

    is_active: Mapped[bool] = mapped_column(default=True, server_default="true")
    is_verified: Mapped[bool] = mapped_column(default=False, server_default="false")

    def __repr__(self) -> str:
        return (
            f"<User(id={self.id!r}, username={self.username!r}, email={self.email!r})>"
        )
