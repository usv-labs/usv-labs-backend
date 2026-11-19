import asyncio
import uuid
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import select

from app.core.enums import ReservationStatus, UserRole
from app.database.models.reservation import Reservation
from app.database.models.user import User

pytestmark = pytest.mark.anyio

URL = "/api/v1/reservations"
TZ = ZoneInfo("Europe/Bucharest")
DAY = date.today() + timedelta(days=7)  # always in the future


def at(hhmm: str, day: date = DAY) -> str:
    return datetime.combine(day, time.fromisoformat(hhmm), TZ).isoformat()


def body(lab, start: str = "10:00", end: str = "12:00", **fields) -> dict:
    return {
        "laboratory_id": str(lab.id),
        "start_at": at(start),
        "end_at": at(end),
        "participants": 12,
        **fields,
    }


@pytest.fixture
async def professor(make_user):
    return await make_user(UserRole.PROFESSOR)


@pytest.fixture
async def lab(make_laboratory):
    return await make_laboratory()


async def test_professor_books_directly_as_approved(
    client, professor, lab, session_maker
):
    response = await client.post(
        URL, json=body(lab, purpose="Laborator SI"), headers=professor
    )

    assert response.status_code == 201
    data = response.json()
    assert data["status"] == ReservationStatus.APPROVED
    assert data["laboratory_id"] == str(lab.id)
    assert data["purpose"] == "Laborator SI"
    start = datetime.fromisoformat(data["start_at"])
    assert start == datetime.fromisoformat(at("10:00"))

    async with session_maker() as session:
        stored = await session.get(Reservation, uuid.UUID(data["id"]))
    assert stored.status == ReservationStatus.APPROVED
    assert stored.reviewed_by is None  # a direct booking is not a reviewed request


@pytest.mark.parametrize(
    ("start", "end"),
    [("10:15", "12:00"), ("10:00", "11:45"), ("10:00:30", "12:00")],
    ids=["start-quarter", "end-quarter", "seconds"],
)
async def test_misaligned_interval_is_422(client, professor, lab, start, end):
    response = await client.post(URL, json=body(lab, start, end), headers=professor)

    assert response.status_code == 422


async def test_end_before_start_is_422(client, professor, lab):
    response = await client.post(
        URL, json=body(lab, "12:00", "10:00"), headers=professor
    )

    assert response.status_code == 422


async def test_naive_datetime_is_422(client, professor, lab):
    payload = body(lab) | {"start_at": f"{DAY}T10:00:00", "end_at": f"{DAY}T12:00:00"}

    response = await client.post(URL, json=payload, headers=professor)

    assert response.status_code == 422


async def test_reservation_in_the_past_is_422(client, professor, lab):
    yesterday = date.today() - timedelta(days=1)
    payload = body(lab) | {
        "start_at": at("10:00", yesterday),
        "end_at": at("11:00", yesterday),
    }

    response = await client.post(URL, json=payload, headers=professor)

    assert response.status_code == 422
    assert "future" in response.json()["detail"]


@pytest.mark.parametrize(
    ("start", "end"),
    [("07:30", "09:00"), ("19:00", "20:30")],
    ids=["before-opening", "after-closing"],
)
async def test_outside_laboratory_hours_is_422(client, professor, lab, start, end):
    response = await client.post(URL, json=body(lab, start, end), headers=professor)

    assert response.status_code == 422
    assert "08:00-20:00" in response.json()["detail"]


async def test_booking_can_fill_the_day_from_opening_to_closing(client, professor, lab):
    response = await client.post(
        URL, json=body(lab, "08:00", "20:00"), headers=professor
    )

    assert response.status_code == 201


async def test_more_participants_than_capacity_is_422(client, professor, lab):
    response = await client.post(
        URL, json=body(lab, participants=lab.capacity + 1), headers=professor
    )

    assert response.status_code == 422
    assert "capacity" in response.json()["detail"]


async def test_inactive_or_unknown_laboratory_is_404(
    client, professor, make_laboratory
):
    inactive = await make_laboratory(is_active=False)
    unknown = body(inactive) | {"laboratory_id": str(uuid.uuid4())}

    for payload in (body(inactive), unknown):
        response = await client.post(URL, json=payload, headers=professor)
        assert response.status_code == 404


@pytest.mark.parametrize("role", [UserRole.STUDENT, UserRole.ADMIN])
async def test_other_roles_cannot_book_directly(client, make_user, lab, role):
    response = await client.post(URL, json=body(lab), headers=await make_user(role))

    assert response.status_code == 403


async def test_missing_token_is_401(client, lab):
    response = await client.post(URL, json=body(lab))

    assert response.status_code == 401


async def test_overlap_with_approved_reservation_is_409(client, professor, lab):
    first = await client.post(URL, json=body(lab, "10:00", "12:00"), headers=professor)
    assert first.status_code == 201

    # starts inside the first booking
    response = await client.post(
        URL, json=body(lab, "11:00", "13:00"), headers=professor
    )

    assert response.status_code == 409
    assert response.json()["detail"] == "RESERVATION_OVERLAP"


async def test_touching_reservations_do_not_overlap(client, professor, lab):
    for start, end in (("10:00", "12:00"), ("12:00", "13:00"), ("09:00", "10:00")):
        response = await client.post(URL, json=body(lab, start, end), headers=professor)
        assert response.status_code == 201, (start, end)


async def test_same_slot_in_another_laboratory_is_allowed(
    client, professor, lab, make_laboratory
):
    other = await make_laboratory()

    for laboratory in (lab, other):
        response = await client.post(URL, json=body(laboratory), headers=professor)
        assert response.status_code == 201


async def test_pending_request_does_not_block_a_direct_booking(
    client, professor, lab, make_user, session_maker
):
    await make_user(UserRole.STUDENT)
    async with session_maker() as session:
        student = (
            await session.scalars(select(User).where(User.role == UserRole.STUDENT))
        ).one()
        session.add(
            Reservation(
                laboratory_id=lab.id,
                user_id=student.id,
                start_at=datetime.fromisoformat(at("10:00")),
                end_at=datetime.fromisoformat(at("12:00")),
                participants=3,
                status=ReservationStatus.PENDING,
            )
        )
        await session.commit()

    response = await client.post(URL, json=body(lab), headers=professor)

    assert response.status_code == 201


async def test_simultaneous_bookings_of_one_slot_only_one_wins(
    client, make_user, lab, session_maker
):
    professors = [await make_user(UserRole.PROFESSOR) for _ in range(5)]

    responses = await asyncio.gather(
        *(client.post(URL, json=body(lab), headers=headers) for headers in professors)
    )

    codes = sorted(r.status_code for r in responses)
    assert codes == [201, 409, 409, 409, 409]
    assert all(
        r.json()["detail"] == "RESERVATION_OVERLAP"
        for r in responses
        if r.status_code == 409
    )
    async with session_maker() as session:
        approved = (
            await session.scalars(
                select(Reservation).where(Reservation.laboratory_id == lab.id)
            )
        ).all()
    assert len(approved) == 1
