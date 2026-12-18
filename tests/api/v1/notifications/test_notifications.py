import uuid
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import select

from app.api.v1.notifications.notifier import notify_reservation_cancelled
from app.core.enums import NotificationType, ReservationStatus, UserRole
from app.database.models.notification import Notification, NotificationPreference
from app.database.models.reservation import Reservation

pytestmark = pytest.mark.anyio

URL = "/api/v1/notifications"
RESERVATIONS = "/api/v1/reservations"
TZ = ZoneInfo("Europe/Bucharest")
DAY = date.today() + timedelta(days=7)


def at(hhmm: str) -> datetime:
    return datetime.combine(DAY, time.fromisoformat(hhmm), TZ)


@pytest.fixture
async def professor(make_account):
    return await make_account(UserRole.PROFESSOR)


@pytest.fixture
async def student(make_account):
    return await make_account(UserRole.STUDENT)


@pytest.fixture
async def lab(make_laboratory):
    return await make_laboratory(code="C201")


@pytest.fixture
def request_for(make_reservation, student, lab):
    """A student's PENDING request in C201 on DAY, local times."""

    async def make(start="10:00", end="11:30", **fields):
        return await make_reservation(lab, student[0], at(start), at(end), **fields)

    return make


@pytest.fixture
def add_notification(session_maker):
    async def add(user, message="Test", is_read=False, created_at=None):
        async with session_maker() as session:
            notification = Notification(
                user_id=user.id,
                type=NotificationType.REQUEST_APPROVED,
                message=message,
                is_read=is_read,
            )
            if created_at is not None:
                notification.created_at = created_at
            session.add(notification)
            await session.commit()
        return notification

    return add


async def notifications_of(session_maker, user) -> list[Notification]:
    async with session_maker() as session:
        result = await session.scalars(
            select(Notification).where(Notification.user_id == user.id)
        )
        return list(result)


async def turn_off(session_maker, user, type_: NotificationType):
    async with session_maker() as session:
        session.add(NotificationPreference(user_id=user.id, type=type_, in_app=False))
        await session.commit()


# --- created by the reservations ---------------------------------------------


async def test_approving_a_request_notifies_the_student(
    client, professor, student, request_for, session_maker
):
    reservation = await request_for()

    response = await client.post(
        f"{RESERVATIONS}/{reservation.id}/approve", headers=professor[1]
    )

    assert response.status_code == 200
    [notification] = await notifications_of(session_maker, student[0])
    assert notification.type == NotificationType.REQUEST_APPROVED
    assert notification.reservation_id == reservation.id
    assert not notification.is_read
    assert notification.message == (
        f"Cererea ta pentru C201, {DAY:%d.%m.%Y}, 10:00–11:30 a fost aprobată."
    )
    # nothing for the professor who approved it
    assert await notifications_of(session_maker, professor[0]) == []


async def test_rejecting_a_request_notifies_the_student_with_the_reason(
    client, professor, student, request_for, session_maker
):
    reservation = await request_for()

    response = await client.post(
        f"{RESERVATIONS}/{reservation.id}/reject",
        headers=professor[1],
        json={"reason": "Laboratorul e închis pentru examen."},
    )

    assert response.status_code == 200
    [notification] = await notifications_of(session_maker, student[0])
    assert notification.type == NotificationType.REQUEST_REJECTED
    assert notification.message.endswith(
        "a fost respinsă. Motiv: Laboratorul e închis pentru examen."
    )


async def test_rejecting_without_reason_has_no_reason_in_the_message(
    client, professor, student, request_for, session_maker
):
    reservation = await request_for()

    await client.post(
        f"{RESERVATIONS}/{reservation.id}/reject", headers=professor[1], json={}
    )

    [notification] = await notifications_of(session_maker, student[0])
    assert notification.message.endswith("a fost respinsă.")


async def test_turned_off_preference_creates_no_notification(
    client, professor, student, request_for, session_maker
):
    await turn_off(session_maker, student[0], NotificationType.REQUEST_APPROVED)
    approved = await request_for("10:00", "11:00")
    rejected = await request_for("12:00", "13:00")

    await client.post(f"{RESERVATIONS}/{approved.id}/approve", headers=professor[1])
    await client.post(f"{RESERVATIONS}/{rejected.id}/reject", headers=professor[1])

    # only the approval type is off: the rejection still arrives
    [notification] = await notifications_of(session_maker, student[0])
    assert notification.type == NotificationType.REQUEST_REJECTED


async def test_failed_approval_leaves_no_notification(
    client, professor, student, lab, request_for, make_reservation, session_maker
):
    reservation = await request_for("10:00", "12:00")
    # the slot was booked meanwhile: the approval is refused (409)
    await make_reservation(
        lab, professor[0], at("11:00"), at("13:00"), ReservationStatus.APPROVED
    )

    response = await client.post(
        f"{RESERVATIONS}/{reservation.id}/approve", headers=professor[1]
    )

    assert response.status_code == 409
    assert await notifications_of(session_maker, student[0]) == []


async def test_cancelled_approved_reservation_notifies_the_reviewer(
    professor, student, request_for, session_maker
):
    now = datetime.now(TZ)
    reservation = await request_for(
        status=ReservationStatus.CANCELLED,
        reviewed_by=professor[0].id,
        reviewed_at=now - timedelta(days=1),
        cancelled_at=now,
    )

    async with session_maker() as session:
        row = await session.get(Reservation, reservation.id)
        await notify_reservation_cancelled(session, row)
        await session.commit()

    [notification] = await notifications_of(session_maker, professor[0])
    assert notification.type == NotificationType.RESERVATION_CANCELLED
    assert "a fost anulată" in notification.message
    assert await notifications_of(session_maker, student[0]) == []


async def test_cancelled_unreviewed_reservation_notifies_nobody(
    professor, request_for, session_maker
):
    reservation = await request_for(
        status=ReservationStatus.CANCELLED, cancelled_at=datetime.now(TZ)
    )

    async with session_maker() as session:
        row = await session.get(Reservation, reservation.id)
        assert await notify_reservation_cancelled(session, row) is None


async def test_cancelling_an_approved_request_notifies_the_professor(
    client, professor, student, request_for, session_maker
):
    reservation = await request_for()
    await client.post(f"{RESERVATIONS}/{reservation.id}/approve", headers=professor[1])

    response = await client.post(
        f"{RESERVATIONS}/{reservation.id}/cancel", headers=student[1]
    )

    assert response.status_code == 200
    [notification] = await notifications_of(session_maker, professor[0])
    assert notification.type == NotificationType.RESERVATION_CANCELLED
    assert notification.reservation_id == reservation.id
    assert notification.message == (
        "Rezervarea aprobată de tine pentru "
        f"C201, {DAY:%d.%m.%Y}, 10:00–11:30 a fost anulată."
    )
    # the student only has the approval, not a notice of their own cancel
    types = [n.type for n in await notifications_of(session_maker, student[0])]
    assert types == [NotificationType.REQUEST_APPROVED]


async def test_withdrawing_a_pending_request_notifies_nobody(
    client, professor, student, request_for, session_maker
):
    reservation = await request_for()

    response = await client.post(
        f"{RESERVATIONS}/{reservation.id}/cancel", headers=student[1]
    )

    assert response.status_code == 200
    assert await notifications_of(session_maker, professor[0]) == []
    assert await notifications_of(session_maker, student[0]) == []


async def test_refused_late_cancellation_leaves_no_notification(
    client, professor, student, lab, make_reservation, session_maker
):
    # approved by the professor, starting in a few hours: needs accept_penalty
    now = datetime.now(TZ).replace(second=0, microsecond=0)
    start = now + timedelta(hours=3, minutes=30 - now.minute % 30)
    reservation = await make_reservation(
        lab,
        student[0],
        start,
        start + timedelta(hours=1),
        ReservationStatus.APPROVED,
        reviewed_by=professor[0].id,
        reviewed_at=now,
    )

    response = await client.post(
        f"{RESERVATIONS}/{reservation.id}/cancel", headers=student[1]
    )

    assert response.status_code == 409  # LATE_CANCELLATION, nothing changed
    assert await notifications_of(session_maker, professor[0]) == []


async def test_cancel_notification_respects_the_professors_preference(
    client, professor, student, request_for, session_maker
):
    await turn_off(session_maker, professor[0], NotificationType.RESERVATION_CANCELLED)
    reservation = await request_for()
    await client.post(f"{RESERVATIONS}/{reservation.id}/approve", headers=professor[1])

    await client.post(f"{RESERVATIONS}/{reservation.id}/cancel", headers=student[1])

    assert await notifications_of(session_maker, professor[0]) == []


# --- GET /notifications ------------------------------------------------------


async def test_list_requires_login(client):
    response = await client.get(URL)

    assert response.status_code == 401


async def test_list_shows_unread_first_then_newest(client, student, add_notification):
    now = datetime.now(TZ)
    await add_notification(student[0], "veche citită", True, now - timedelta(days=3))
    await add_notification(student[0], "nouă citită", True, now - timedelta(hours=1))
    await add_notification(student[0], "veche necitită", False, now - timedelta(days=2))
    await add_notification(student[0], "nouă necitită", False, now)

    response = await client.get(URL, headers=student[1])

    assert response.status_code == 200
    body = response.json()
    assert [n["message"] for n in body["items"]] == [
        "nouă necitită",
        "veche necitită",
        "nouă citită",
        "veche citită",
    ]
    assert body["unread_count"] == 2
    assert body["total"] == 4


async def test_list_is_paginated_and_counts_all_unread(
    client, student, add_notification
):
    for number in range(5):
        await add_notification(student[0], f"n{number}")

    response = await client.get(URL, headers=student[1], params={"page_size": 2})

    body = response.json()
    assert len(body["items"]) == 2
    assert body["pages"] == 3
    assert body["unread_count"] == 5  # all of them, not only this page


async def test_users_see_only_their_own_notifications(
    client, student, professor, add_notification
):
    await add_notification(professor[0], "a profesorului")
    await add_notification(student[0], "a studentului")

    response = await client.get(URL, headers=student[1])

    assert [n["message"] for n in response.json()["items"]] == ["a studentului"]
    assert response.json()["unread_count"] == 1


# --- POST /notifications/{id}/read and /read-all -----------------------------


async def test_reading_marks_the_notification_read(client, student, add_notification):
    notification = await add_notification(student[0])

    response = await client.post(f"{URL}/{notification.id}/read", headers=student[1])

    assert response.status_code == 200
    assert response.json()["is_read"] is True
    listing = await client.get(URL, headers=student[1])
    assert listing.json()["unread_count"] == 0
    # reading it again is fine
    again = await client.post(f"{URL}/{notification.id}/read", headers=student[1])
    assert again.status_code == 200


async def test_another_user_cannot_read_or_see_it(
    client, student, professor, add_notification, session_maker
):
    notification = await add_notification(student[0])

    response = await client.post(f"{URL}/{notification.id}/read", headers=professor[1])

    assert response.status_code == 404  # not revealed as someone else's
    [row] = await notifications_of(session_maker, student[0])
    assert row.is_read is False
    listing = await client.get(URL, headers=professor[1])
    assert listing.json()["items"] == []


async def test_unknown_notification_is_404(client, student):
    response = await client.post(f"{URL}/{uuid.uuid4()}/read", headers=student[1])

    assert response.status_code == 404


async def test_read_all_marks_only_my_notifications(
    client, student, professor, add_notification, session_maker
):
    for _ in range(3):
        await add_notification(student[0])
    await add_notification(professor[0])

    response = await client.post(f"{URL}/read-all", headers=student[1])

    assert response.status_code == 204
    assert all(n.is_read for n in await notifications_of(session_maker, student[0]))
    [other] = await notifications_of(session_maker, professor[0])
    assert other.is_read is False


async def test_read_all_requires_login(client):
    response = await client.post(f"{URL}/read-all")

    assert response.status_code == 401
