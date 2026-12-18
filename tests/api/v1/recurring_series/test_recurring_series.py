import uuid
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import func, select

from app.api.v1.recurring_series.schemas import RecurringSeriesCreate
from app.api.v1.recurring_series.service import occurrences
from app.core.enums import ReservationStatus, UserRole
from app.database.models.reservation import RecurringSeries, Reservation

pytestmark = pytest.mark.anyio

URL = "/api/v1/recurring-series"
TZ = ZoneInfo("Europe/Bucharest")


def next_weekday(day_of_week: int, after: date | None = None) -> date:
    """The first `day_of_week` (ISO) at least a week from today: always future."""
    start = (after or date.today()) + timedelta(days=7)
    return start + timedelta(days=(day_of_week - start.isoweekday()) % 7)


TUESDAY = 2
FIRST = next_weekday(TUESDAY)


def body(lab, weeks: int = 10, **fields) -> dict:
    """A series on Tuesdays 10:00-12:00, `weeks` occurrences from FIRST."""
    return {
        "laboratory_id": str(lab.id),
        "day_of_week": TUESDAY,
        "start_time": "10:00",
        "end_time": "12:00",
        "start_date": FIRST.isoformat(),
        "end_date": (FIRST + timedelta(weeks=weeks - 1)).isoformat(),
        "participants": 12,
        "purpose": "Laborator SI",
        **fields,
    }


def at(day: date, hhmm: str) -> datetime:
    return datetime.combine(day, time.fromisoformat(hhmm), TZ)


@pytest.fixture
async def professor(make_account):
    return await make_account(UserRole.PROFESSOR)


@pytest.fixture
async def lab(make_laboratory):
    return await make_laboratory()


async def series_reservations(session_maker, series_id) -> list[Reservation]:
    async with session_maker() as session:
        rows = await session.scalars(
            select(Reservation)
            .where(Reservation.series_id == uuid.UUID(str(series_id)))
            .order_by(Reservation.start_at)
        )
        return list(rows)


async def test_creates_one_approved_reservation_per_week(
    client, professor, lab, session_maker
):
    user, headers = professor

    response = await client.post(URL, json=body(lab, weeks=10), headers=headers)

    assert response.status_code == 201
    data = response.json()
    assert data["reservations_count"] == 10
    assert data["professor_id"] == str(user.id)
    assert data["day_of_week"] == TUESDAY

    rows = await series_reservations(session_maker, data["id"])
    assert len(rows) == 10
    for week, row in enumerate(rows):
        day = FIRST + timedelta(weeks=week)
        assert row.status == ReservationStatus.APPROVED
        assert row.user_id == user.id
        assert row.participants == 12
        assert row.purpose == "Laborator SI"
        assert row.start_at == at(day, "10:00")
        assert row.end_at == at(day, "12:00")


async def test_start_date_on_another_weekday_starts_on_the_next_match(
    client, professor, lab, session_maker
):
    _user, headers = professor
    monday = FIRST - timedelta(days=1)

    response = await client.post(
        URL,
        json=body(lab, start_date=monday.isoformat(), end_date=FIRST.isoformat()),
        headers=headers,
    )

    assert response.status_code == 201
    rows = await series_reservations(session_maker, response.json()["id"])
    assert [r.start_at for r in rows] == [at(FIRST, "10:00")]


async def test_a_booked_week_rejects_the_whole_series(
    client, professor, lab, make_account, make_reservation, session_maker
):
    _user, headers = professor
    other, _ = await make_account(UserRole.PROFESSOR)
    taken = FIRST + timedelta(weeks=3)
    await make_reservation(
        lab,
        other,
        at(taken, "11:00"),
        at(taken, "13:00"),
        status=ReservationStatus.APPROVED,
    )

    response = await client.post(URL, json=body(lab, weeks=10), headers=headers)

    assert response.status_code == 409
    assert response.json()["detail"] == f"SERIES_OVERLAP: {taken.isoformat()}"
    async with session_maker() as session:
        assert await session.scalar(select(func.count(RecurringSeries.id))) == 0
        assert await session.scalar(select(func.count(Reservation.id))) == 1


async def test_a_pending_request_does_not_block_the_series(
    client, professor, lab, make_account, make_reservation
):
    _user, headers = professor
    student, _ = await make_account(UserRole.STUDENT)
    await make_reservation(lab, student, at(FIRST, "10:00"), at(FIRST, "12:00"))

    response = await client.post(URL, json=body(lab), headers=headers)

    assert response.status_code == 201


@pytest.mark.parametrize("role", [UserRole.STUDENT, UserRole.ADMIN])
async def test_only_professors_create_a_series(client, make_user, lab, role):
    headers = await make_user(role)

    response = await client.post(URL, json=body(lab), headers=headers)

    assert response.status_code == 403


@pytest.mark.parametrize(
    "fields",
    [
        {"start_time": "10:15"},
        {"end_time": "11:45"},
        {"start_time": "12:00", "end_time": "10:00"},
        {"day_of_week": 8},
        {"end_date": (FIRST - timedelta(days=1)).isoformat()},
        {"end_date": (FIRST + timedelta(weeks=27)).isoformat()},
        {"end_date": (FIRST + timedelta(days=5)).isoformat(), "day_of_week": 1},
        {"start_time": "07:00"},
        {"end_time": "21:00"},
        {"participants": 21},
        {"participants": 0},
    ],
    ids=[
        "start-quarter",
        "end-quarter",
        "end-before-start",
        "day-8",
        "end-date-before-start-date",
        "longer-than-26-weeks",
        "no-matching-day",
        "before-opening",
        "after-closing",
        "over-capacity",
        "no-participants",
    ],
)
async def test_invalid_series_is_422(client, professor, lab, fields):
    _user, headers = professor

    response = await client.post(URL, json=body(lab, **fields), headers=headers)

    assert response.status_code == 422


async def test_a_first_occurrence_already_started_is_422(
    client, professor, make_laboratory
):
    _user, headers = professor
    all_day = await make_laboratory(open_time=time(0, 0), close_time=time(23, 30))
    today = datetime.now(TZ).date()
    payload = body(
        all_day,
        day_of_week=today.isoweekday(),
        start_date=today.isoformat(),
        end_date=(today + timedelta(weeks=4)).isoformat(),
        start_time="00:00",  # today at midnight: already passed
        end_time="00:30",
    )

    response = await client.post(URL, json=payload, headers=headers)

    assert response.status_code == 422


async def test_occurrences_keep_local_hours_across_daylight_saving():
    # Romania moves to summer time on Sunday 28 March 2027
    payload = RecurringSeriesCreate(
        laboratory_id=uuid.uuid4(),
        day_of_week=1,
        start_time=time(10, 0),
        end_time=time(12, 0),
        start_date=date(2027, 3, 22),
        end_date=date(2027, 3, 29),
        participants=5,
    )

    weeks = occurrences(payload, TZ)

    assert [start.astimezone(TZ).hour for start, _ in weeks] == [10, 10]
    assert [start.astimezone(UTC).hour for start, _ in weeks] == [8, 7]


async def test_unknown_or_inactive_laboratory_is_404(
    client, professor, make_laboratory
):
    _user, headers = professor
    inactive = await make_laboratory(is_active=False)
    unknown = {"laboratory_id": str(uuid.uuid4())}

    for payload in (body(inactive), {**body(inactive), **unknown}):
        response = await client.post(URL, json=payload, headers=headers)
        assert response.status_code == 404


async def test_list_returns_only_my_series_with_counts(
    client, professor, make_account, lab
):
    _user, headers = professor
    _other, other_headers = await make_account(UserRole.PROFESSOR)
    mine = (await client.post(URL, json=body(lab, weeks=3), headers=headers)).json()
    await client.post(
        URL, json=body(lab, weeks=2, day_of_week=4), headers=other_headers
    )

    response = await client.get(URL, headers=headers)

    assert response.status_code == 200
    data = response.json()
    assert [s["id"] for s in data] == [mine["id"]]
    assert data[0]["reservations_count"] == 3


async def test_students_have_no_series(client, make_user):
    headers = await make_user(UserRole.STUDENT)

    response = await client.get(URL, headers=headers)

    assert response.status_code == 403


async def test_cancel_cancels_only_future_occurrences(
    client, professor, lab, make_reservation, session_maker
):
    user, headers = professor
    created = (await client.post(URL, json=body(lab, weeks=4), headers=headers)).json()
    # an occurrence that already happened stays as history
    past_day = date.today() - timedelta(days=7)
    past = await make_reservation(
        lab,
        user,
        at(past_day, "10:00"),
        at(past_day, "12:00"),
        status=ReservationStatus.APPROVED,
        series_id=uuid.UUID(created["id"]),
    )

    response = await client.delete(f"{URL}/{created['id']}", headers=headers)

    assert response.status_code == 204
    rows = await series_reservations(session_maker, created["id"])
    by_id = {row.id: row for row in rows}
    assert by_id.pop(past.id).status == ReservationStatus.APPROVED
    assert len(by_id) == 4
    for row in by_id.values():
        assert row.status == ReservationStatus.CANCELLED
        assert row.cancelled_at is not None

    listed = (await client.get(URL, headers=headers)).json()
    assert listed[0]["reservations_count"] == 1  # only the past one is still booked

    again = await client.delete(f"{URL}/{created['id']}", headers=headers)
    assert again.status_code == 204


async def test_cancelled_series_frees_the_weekly_slot(client, professor, lab):
    _user, headers = professor
    created = (await client.post(URL, json=body(lab, weeks=2), headers=headers)).json()
    await client.delete(f"{URL}/{created['id']}", headers=headers)

    response = await client.post(
        "/api/v1/reservations",
        json={
            "laboratory_id": str(lab.id),
            "start_at": at(FIRST, "10:00").isoformat(),
            "end_at": at(FIRST, "12:00").isoformat(),
            "participants": 5,
        },
        headers=headers,
    )

    assert response.status_code == 201


async def test_only_the_owner_cancels_a_series(
    client, professor, make_account, lab, session_maker
):
    _user, headers = professor
    _other, other_headers = await make_account(UserRole.PROFESSOR)
    created = (await client.post(URL, json=body(lab, weeks=2), headers=headers)).json()

    response = await client.delete(f"{URL}/{created['id']}", headers=other_headers)

    assert response.status_code == 403
    rows = await series_reservations(session_maker, created["id"])
    assert all(r.status == ReservationStatus.APPROVED for r in rows)


async def test_cancel_unknown_series_is_404(client, professor):
    _user, headers = professor

    response = await client.delete(f"{URL}/{uuid.uuid4()}", headers=headers)

    assert response.status_code == 404
