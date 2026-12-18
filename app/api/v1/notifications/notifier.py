"""Creating notifications from other features (reservations, waitlist...).

`notify_*` only add rows to the caller's session: they are committed together
with the change they describe (an approval rolled back by an overlap leaves no
notification behind).
"""

import uuid
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.enums import NotificationType
from app.core.settings import settings
from app.database.models.laboratory import Laboratory
from app.database.models.notification import Notification, NotificationPreference
from app.database.models.reservation import Reservation


async def wants_in_app(
    session: AsyncSession, user_id: uuid.UUID, type_: NotificationType
) -> bool:
    """In-app notifications are on unless the user turned this type off."""
    with session.no_autoflush:
        in_app = await session.scalar(
            select(NotificationPreference.in_app).where(
                NotificationPreference.user_id == user_id,
                NotificationPreference.type == type_,
            )
        )
    return in_app is not False


async def notify(
    session: AsyncSession,
    user_id: uuid.UUID,
    type_: NotificationType,
    message: str,
    reservation_id: uuid.UUID | None = None,
) -> Notification | None:
    """Adds a notification for `user_id`, unless their preferences turn it off."""
    if not await wants_in_app(session, user_id, type_):
        return None
    notification = Notification(
        user_id=user_id, type=type_, message=message, reservation_id=reservation_id
    )
    session.add(notification)
    return notification


async def _describe(session: AsyncSession, reservation: Reservation) -> str:
    """ "C201, joi 19.12.2026, 10:00–11:30" in the app's time zone."""
    # no autoflush: the caller's pending change (e.g. a reservation becoming
    # APPROVED) must reach the database in its own commit, where an overlap
    # is caught and turned into a 409
    with session.no_autoflush:
        code = await session.scalar(
            select(Laboratory.code).where(Laboratory.id == reservation.laboratory_id)
        )
    zone = ZoneInfo(settings.TIMEZONE)
    start = reservation.start_at.astimezone(zone)
    end = reservation.end_at.astimezone(zone)
    return f"{code}, {start:%d.%m.%Y}, {start:%H:%M}–{end:%H:%M}"


async def notify_request_approved(
    session: AsyncSession, reservation: Reservation
) -> Notification | None:
    what = await _describe(session, reservation)
    return await notify(
        session,
        reservation.user_id,
        NotificationType.REQUEST_APPROVED,
        f"Cererea ta pentru {what} a fost aprobată.",
        reservation.id,
    )


async def notify_request_rejected(
    session: AsyncSession, reservation: Reservation
) -> Notification | None:
    what = await _describe(session, reservation)
    reason = (reservation.rejection_reason or "").strip()
    message = f"Cererea ta pentru {what} a fost respinsă."
    if reason:
        message += f" Motiv: {reason}"
    return await notify(
        session,
        reservation.user_id,
        NotificationType.REQUEST_REJECTED,
        message,
        reservation.id,
    )


async def notify_reservation_cancelled(
    session: AsyncSession, reservation: Reservation
) -> Notification | None:
    """A reservation approved by a professor was cancelled by its owner: tell
    the professor who approved it (nobody else is affected by a direct
    booking or an unanswered request)."""
    reviewer = reservation.reviewed_by
    if reviewer is None or reviewer == reservation.user_id:
        return None
    what = await _describe(session, reservation)
    return await notify(
        session,
        reviewer,
        NotificationType.RESERVATION_CANCELLED,
        f"Rezervarea aprobată de tine pentru {what} a fost anulată.",
        reservation.id,
    )
