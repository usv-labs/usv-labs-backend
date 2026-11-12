from enum import StrEnum

from sqlalchemy import Enum as SAEnum

from app.core.enums import NotificationType, ReservationStatus, UserRole, WaitlistStatus


def pg_enum(enum_cls: type[StrEnum], name: str) -> SAEnum:
    """Native Postgres ENUM stored by value (values match the ERD / SQL schema)."""
    return SAEnum(
        enum_cls,
        name=name,
        values_callable=lambda members: [m.value for m in members],
    )


user_role = pg_enum(UserRole, "user_role")
reservation_status = pg_enum(ReservationStatus, "reservation_status")
notification_type = pg_enum(NotificationType, "notification_type")
waitlist_status = pg_enum(WaitlistStatus, "waitlist_status")
