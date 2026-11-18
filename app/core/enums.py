from enum import StrEnum


class Environment(StrEnum):
    DEVELOPMENT = "dev"
    PRODUCTION = "prod"


class LogLevel(StrEnum):
    DEBUG = "DEBUG"
    INFO = "INFO"
    WARNING = "WARNING"
    ERROR = "ERROR"
    CRITICAL = "CRITICAL"


class UserRole(StrEnum):
    STUDENT = "STUDENT"
    PROFESSOR = "PROFESSOR"
    ADMIN = "ADMIN"


class ReservationStatus(StrEnum):
    PENDING = "PENDING"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    CANCELLED = "CANCELLED"
    EXPIRED = "EXPIRED"
    COMPLETED = "COMPLETED"


class SlotState(StrEnum):
    """State of one 30-minute slot in a laboratory's availability calendar."""

    FREE = "FREE"
    OCCUPIED = "OCCUPIED"  # an approved (or already held) reservation
    PENDING = "PENDING"  # only unreviewed student requests; can still be requested


class NotificationType(StrEnum):
    REQUEST_APPROVED = "REQUEST_APPROVED"
    REQUEST_REJECTED = "REQUEST_REJECTED"
    RESERVATION_CANCELLED = "RESERVATION_CANCELLED"
    WAITLIST_SLOT_FREE = "WAITLIST_SLOT_FREE"
    RESERVATION_REMINDER = "RESERVATION_REMINDER"


class WaitlistStatus(StrEnum):
    WAITING = "WAITING"
    NOTIFIED = "NOTIFIED"
    EXPIRED = "EXPIRED"
