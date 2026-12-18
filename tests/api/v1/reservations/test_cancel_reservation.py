"""KAN-95: POST /reservations/{id}/cancel with the 24-hour rule."""

import uuid
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import select

from app.core.enums import ReservationStatus, UserRole
from app.database.models.notification import Penalty
from app.database.models.reservation import Reservation

pytestmark = pytest.mark.anyio

URL = "/api/v1/reservations"
TZ = ZoneInfo("Europe/Bucharest")
S = ReservationStatus


def soon(hours: float) -> datetime:
    """A slot boundary (:00 / :30) about `hours` from now, in UTC."""
    now = datetime.now(UTC).replace(second=0, microsecond=0)
    boundary = now + timedelta(minutes=30 - now.minute % 30)
    return boundary + timedelta(hours=hours)


def local(day: date, hhmm: str) -> datetime:
    """`hhmm` on `day`, Bucharest time (inside the lab's 08:00 – 20:00)."""
    return datetime.combine(day, time.fromisoformat(hhmm), TZ)


IN_A_WEEK = date.today() + timedelta(days=7)


@pytest.fixture
async def student(make_account):
    return await make_account(UserRole.STUDENT)


@pytest.fixture
async def professor(make_account):
    return await make_account(UserRole.PROFESSOR)


@pytest.fixture
async def lab(make_laboratory):
    return await make_laboratory()


async def cancel(client, reservation_id, headers, body=None):
    return await client.post(
        f"{URL}/{reservation_id}/cancel", headers=headers, json=body
    )


async def stored(session_maker, reservation_id) -> Reservation:
    async with session_maker() as session:
        return await session.get(Reservation, reservation_id)


async def penalties_of(session_maker, user_id) -> list[Penalty]:
    async with session_maker() as session:
        rows = await session.scalars(select(Penalty).where(Penalty.user_id == user_id))
        return list(rows)


async def test_cancelling_a_pending_request_needs_no_confirmation(
    client, session_maker, student, lab, make_reservation
):
    # even a request for a slot in 2 hours: the 24 h rule is for bookings only
    user, headers = student
    request = await make_reservation(lab, user, soon(2), soon(3), S.PENDING)

    response = await cancel(client, request.id, headers)

    assert response.status_code == 200
    body = response.json()
    assert body["reservation"]["status"] == "CANCELLED"
    assert body["reservation"]["cancelled_at"] is not None
    assert body["penalty"] is None
    assert (await stored(session_maker, request.id)).status == S.CANCELLED
    assert await penalties_of(session_maker, user.id) == []


async def test_cancelling_in_time_has_no_penalty(
    client, session_maker, student, lab, make_reservation
):
    user, headers = student
    booking = await make_reservation(lab, user, soon(72), soon(74), S.APPROVED)

    response = await cancel(client, booking.id, headers)

    assert response.status_code == 200
    assert response.json()["reservation"]["status"] == "CANCELLED"
    assert response.json()["penalty"] is None
    assert await penalties_of(session_maker, user.id) == []


async def test_late_cancellation_without_confirmation_changes_nothing(
    client, session_maker, student, lab, make_reservation
):
    user, headers = student
    booking = await make_reservation(lab, user, soon(2), soon(4), S.APPROVED)

    response = await cancel(client, booking.id, headers)

    assert response.status_code == 409
    detail = response.json()["detail"]
    assert detail["code"] == "LATE_CANCELLATION"
    until = datetime.now(TZ).date() + timedelta(days=7)
    assert detail["penalty_until"] == until.isoformat()
    assert until.strftime("%d.%m.%Y") in detail["message"]
    row = await stored(session_maker, booking.id)
    assert row.status == S.APPROVED
    assert row.cancelled_at is None
    assert await penalties_of(session_maker, user.id) == []


async def test_accept_penalty_false_is_the_same_as_no_body(
    client, student, lab, make_reservation
):
    user, headers = student
    booking = await make_reservation(lab, user, soon(2), soon(4), S.APPROVED)

    response = await cancel(client, booking.id, headers, {"accept_penalty": False})

    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "LATE_CANCELLATION"


async def test_confirmed_late_cancellation_creates_a_week_long_penalty(
    client, session_maker, student, lab, make_reservation
):
    user, headers = student
    booking = await make_reservation(lab, user, soon(2), soon(4), S.APPROVED)

    response = await cancel(client, booking.id, headers, {"accept_penalty": True})

    assert response.status_code == 200
    body = response.json()
    assert body["reservation"]["status"] == "CANCELLED"
    today = datetime.now(TZ).date()
    assert body["penalty"]["valid_from"] == today.isoformat()
    assert body["penalty"]["valid_until"] == (today + timedelta(days=7)).isoformat()
    [penalty] = await penalties_of(session_maker, user.id)
    assert penalty.reservation_id == booking.id
    assert (await stored(session_maker, booking.id)).status == S.CANCELLED


async def test_the_penalty_blocks_new_requests(client, student, lab, make_reservation):
    user, headers = student
    booking = await make_reservation(lab, user, soon(2), soon(4), S.APPROVED)
    await cancel(client, booking.id, headers, {"accept_penalty": True})

    response = await client.post(
        URL,
        headers=headers,
        json={
            "laboratory_id": str(lab.id),
            "start_at": local(IN_A_WEEK, "10:00").isoformat(),
            "end_at": local(IN_A_WEEK, "11:00").isoformat(),
            "participants": 2,
        },
    )

    assert response.status_code == 403
    assert response.json()["detail"] == "ACTIVE_PENALTY"


async def test_a_cancelled_booking_frees_the_slot(
    client, professor, make_account, lab, make_reservation
):
    user, headers = professor
    start, end = local(IN_A_WEEK, "12:00"), local(IN_A_WEEK, "14:00")
    booking = await make_reservation(lab, user, start, end, S.APPROVED)
    _other, other_headers = await make_account(UserRole.PROFESSOR)
    payload = {
        "laboratory_id": str(lab.id),
        "start_at": start.isoformat(),
        "end_at": end.isoformat(),
        "participants": 10,
    }
    taken = await client.post(URL, headers=other_headers, json=payload)
    assert taken.status_code == 409

    assert (await cancel(client, booking.id, headers)).status_code == 200

    booked = await client.post(URL, headers=other_headers, json=payload)
    assert booked.status_code == 201


async def test_only_the_owner_can_cancel(
    client, session_maker, student, make_account, lab, make_reservation
):
    user, _ = student
    booking = await make_reservation(lab, user, soon(72), soon(74), S.APPROVED)
    for role in (UserRole.STUDENT, UserRole.PROFESSOR, UserRole.ADMIN):
        _someone, headers = await make_account(role)

        response = await cancel(client, booking.id, headers)

        assert response.status_code == 403
    assert (await stored(session_maker, booking.id)).status == S.APPROVED


async def test_a_started_reservation_cannot_be_cancelled(
    client, session_maker, student, lab, make_reservation
):
    user, headers = student
    booking = await make_reservation(lab, user, soon(-1), soon(1), S.APPROVED)

    response = await cancel(client, booking.id, headers, {"accept_penalty": True})

    assert response.status_code == 409
    assert response.json()["detail"] == "RESERVATION_ALREADY_STARTED"
    assert (await stored(session_maker, booking.id)).status == S.APPROVED


@pytest.mark.parametrize("status", [S.CANCELLED, S.REJECTED, S.COMPLETED, S.EXPIRED])
async def test_only_pending_or_approved_can_be_cancelled(
    client, student, lab, make_reservation, status
):
    user, headers = student
    extra = {
        S.CANCELLED: {"cancelled_at": datetime.now(UTC)},
        S.REJECTED: {"rejection_reason": ""},
    }.get(status, {})
    reservation = await make_reservation(lab, user, soon(72), soon(74), status, **extra)

    response = await cancel(client, reservation.id, headers)

    assert response.status_code == 409
    assert response.json()["detail"] == "RESERVATION_NOT_CANCELLABLE"


async def test_unknown_reservation_is_404(client, student):
    _user, headers = student

    response = await cancel(client, uuid.uuid4(), headers)

    assert response.status_code == 404


async def test_cancel_needs_a_login(client, student, lab, make_reservation):
    user, _ = student
    booking = await make_reservation(lab, user, soon(72), soon(74), S.APPROVED)

    response = await cancel(client, booking.id, {})

    assert response.status_code == 401
