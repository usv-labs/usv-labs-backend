import asyncio
import uuid
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

import pytest

from app.core.enums import ReservationStatus, UserRole
from app.database.models.reservation import Reservation

pytestmark = pytest.mark.anyio

URL = "/api/v1/reservations"
TO_REVIEW = {"scope": "toReview", "status": "PENDING"}
TZ = ZoneInfo("Europe/Bucharest")
DAY = date.today() + timedelta(days=7)


def at(hhmm: str, day: date = DAY) -> datetime:
    return datetime.combine(day, time.fromisoformat(hhmm), TZ)


@pytest.fixture
async def professor(make_account):
    return await make_account(UserRole.PROFESSOR)


@pytest.fixture
async def student(make_account):
    return await make_account(UserRole.STUDENT)


@pytest.fixture
async def lab(make_laboratory):
    return await make_laboratory()


@pytest.fixture
def request_for(make_reservation, student, lab):
    """A student's PENDING request in `lab` (times on DAY, local)."""

    async def make(start="10:00", end="12:00", **fields):
        return await make_reservation(lab, student[0], at(start), at(end), **fields)

    return make


async def get_status(session_maker, reservation_id) -> Reservation:
    async with session_maker() as session:
        return await session.get(Reservation, reservation_id)


# --- GET /reservations?scope=toReview ----------------------------------------


async def test_professor_lists_upcoming_pending_requests(
    client, professor, student, lab, request_for, make_reservation
):
    later = await request_for("14:00", "15:00")
    sooner = await request_for("09:00", "10:00", purpose="Proiect licenta")
    # not listed: already decided, or in the past
    await make_reservation(
        lab, student[0], at("16:00"), at("17:00"), ReservationStatus.APPROVED
    )
    yesterday = date.today() - timedelta(days=1)
    await make_reservation(
        lab, student[0], at("10:00", yesterday), at("11:00", yesterday)
    )

    response = await client.get(URL, params=TO_REVIEW, headers=professor[1])

    assert response.status_code == 200
    page = response.json()
    assert page["total"] == 2
    assert [item["id"] for item in page["items"]] == [str(sooner.id), str(later.id)]
    first = page["items"][0]
    assert first["status"] == "PENDING"
    assert first["purpose"] == "Proiect licenta"
    assert first["user"] == {
        "id": str(student[0].id),
        "display_name": student[0].display_name,
        "email": student[0].email,
    }
    assert first["laboratory"] == {
        "id": str(lab.id),
        "code": lab.code,
        "name": lab.name,
    }


async def test_list_shows_requests_from_every_student(
    client, professor, make_account, lab, make_reservation
):
    for hhmm in ("10:00", "12:00", "14:00"):
        other, _ = await make_account(UserRole.STUDENT)
        start = at(hhmm)
        await make_reservation(lab, other, start, start + timedelta(hours=1))

    response = await client.get(URL, params=TO_REVIEW, headers=professor[1])

    assert response.json()["total"] == 3


async def test_list_filters_by_status_and_paginates(client, professor, request_for):
    for hhmm in ("08:00", "09:00", "10:00"):
        start = at(hhmm)
        await request_for(hhmm, (start + timedelta(hours=1)).strftime("%H:%M"))
    await request_for(
        "15:00", "16:00", status=ReservationStatus.REJECTED, rejection_reason="Ocupat"
    )

    first_page = await client.get(
        URL, params=TO_REVIEW | {"page_size": 2}, headers=professor[1]
    )
    rejected = await client.get(
        URL, params={"scope": "toReview", "status": "REJECTED"}, headers=professor[1]
    )

    assert first_page.json()["total"] == 3
    assert len(first_page.json()["items"]) == 2
    assert first_page.json()["pages"] == 2
    assert [i["rejection_reason"] for i in rejected.json()["items"]] == ["Ocupat"]


async def test_status_defaults_to_pending(client, professor, request_for):
    await request_for()

    response = await client.get(URL, params={"scope": "toReview"}, headers=professor[1])

    assert response.json()["total"] == 1


async def test_scope_is_required(client, professor):
    response = await client.get(URL, headers=professor[1])

    assert response.status_code == 422


@pytest.mark.parametrize("role", [UserRole.STUDENT, UserRole.ADMIN])
async def test_only_professors_see_the_review_list(client, make_user, role):
    response = await client.get(URL, params=TO_REVIEW, headers=await make_user(role))

    assert response.status_code == 403


# --- POST /reservations/{id}/approve -----------------------------------------


async def test_approve_marks_the_request_approved_and_reviewed(
    client, professor, request_for, session_maker
):
    pending = await request_for()

    response = await client.post(f"{URL}/{pending.id}/approve", headers=professor[1])

    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "APPROVED"
    assert data["reviewed_by"] == str(professor[0].id)
    assert data["reviewed_at"] is not None
    stored = await get_status(session_maker, pending.id)
    assert stored.status == ReservationStatus.APPROVED


async def test_approved_request_occupies_the_slot(client, professor, lab, request_for):
    pending = await request_for("10:00", "12:00")
    await client.post(f"{URL}/{pending.id}/approve", headers=professor[1])

    direct = await client.post(
        URL,
        json={
            "laboratory_id": str(lab.id),
            "start_at": at("11:00").isoformat(),
            "end_at": at("12:00").isoformat(),
            "participants": 5,
        },
        headers=professor[1],
    )

    assert direct.status_code == 409
    assert direct.json()["detail"] == "RESERVATION_OVERLAP"


async def test_approve_rechecks_overlaps(client, professor, request_for, session_maker):
    pending = await request_for("10:00", "12:00")
    # the slot was booked directly after the student sent the request
    await request_for("11:00", "13:00", status=ReservationStatus.APPROVED)

    response = await client.post(f"{URL}/{pending.id}/approve", headers=professor[1])

    assert response.status_code == 409
    assert response.json()["detail"] == "RESERVATION_OVERLAP"
    stored = await get_status(session_maker, pending.id)
    assert stored.status == ReservationStatus.PENDING  # still waiting for a decision


async def test_approve_request_already_processed_by_another_professor(
    client, professor, make_user, request_for
):
    pending = await request_for()
    other_professor = await make_user(UserRole.PROFESSOR)
    await client.post(f"{URL}/{pending.id}/reject", headers=other_professor)

    response = await client.post(f"{URL}/{pending.id}/approve", headers=professor[1])

    assert response.status_code == 409
    assert response.json()["detail"] == "RESERVATION_NOT_PENDING"


async def test_two_professors_approving_at_once_only_one_succeeds(
    client, make_user, request_for, session_maker
):
    pending = await request_for()
    professors = [await make_user(UserRole.PROFESSOR) for _ in range(2)]

    responses = await asyncio.gather(
        *(client.post(f"{URL}/{pending.id}/approve", headers=h) for h in professors)
    )

    assert sorted(r.status_code for r in responses) == [200, 409]
    loser = next(r for r in responses if r.status_code == 409)
    assert loser.json()["detail"] == "RESERVATION_NOT_PENDING"


async def test_approving_two_overlapping_requests_at_once_only_one_wins(
    client, professor, make_user, request_for, session_maker
):
    first = await request_for("10:00", "12:00")
    second = await request_for("11:00", "13:00")
    other_professor = await make_user(UserRole.PROFESSOR)

    responses = await asyncio.gather(
        client.post(f"{URL}/{first.id}/approve", headers=professor[1]),
        client.post(f"{URL}/{second.id}/approve", headers=other_professor),
    )

    assert sorted(r.status_code for r in responses) == [200, 409]
    loser = next(r for r in responses if r.status_code == 409)
    assert loser.json()["detail"] == "RESERVATION_OVERLAP"


async def test_cannot_approve_a_request_that_already_started(
    client, professor, make_reservation, student, lab
):
    now = datetime.now(TZ).replace(minute=0, second=0, microsecond=0)
    started = await make_reservation(lab, student[0], now, now + timedelta(hours=2))

    response = await client.post(f"{URL}/{started.id}/approve", headers=professor[1])

    assert response.status_code == 409
    assert response.json()["detail"] == "RESERVATION_ALREADY_STARTED"


# --- POST /reservations/{id}/reject ------------------------------------------


async def test_reject_with_reason(client, professor, request_for, session_maker):
    pending = await request_for()

    response = await client.post(
        f"{URL}/{pending.id}/reject",
        json={"reason": "  Laboratorul este rezervat pentru examen.  "},
        headers=professor[1],
    )

    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "REJECTED"
    assert data["rejection_reason"] == "Laboratorul este rezervat pentru examen."
    assert data["reviewed_by"] == str(professor[0].id)
    stored = await get_status(session_maker, pending.id)
    assert stored.status == ReservationStatus.REJECTED


@pytest.mark.parametrize("payload", [None, {}, {"reason": None}])
async def test_reject_without_reason(client, professor, request_for, payload):
    pending = await request_for()

    response = await client.post(
        f"{URL}/{pending.id}/reject", json=payload, headers=professor[1]
    )

    assert response.status_code == 200
    assert response.json()["status"] == "REJECTED"
    assert response.json()["rejection_reason"] == ""


async def test_cannot_reject_an_approved_reservation(client, professor, request_for):
    approved = await request_for(status=ReservationStatus.APPROVED)

    response = await client.post(f"{URL}/{approved.id}/reject", headers=professor[1])

    assert response.status_code == 409
    assert response.json()["detail"] == "RESERVATION_NOT_PENDING"


@pytest.mark.parametrize("action", ["approve", "reject"])
async def test_unknown_reservation_is_404(client, professor, action):
    response = await client.post(f"{URL}/{uuid.uuid4()}/{action}", headers=professor[1])

    assert response.status_code == 404


@pytest.mark.parametrize("action", ["approve", "reject"])
async def test_students_cannot_review(client, student, request_for, action):
    pending = await request_for()

    response = await client.post(f"{URL}/{pending.id}/{action}", headers=student[1])

    assert response.status_code == 403
