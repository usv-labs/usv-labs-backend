from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

import pytest

from app.core.enums import ReservationStatus, UserRole
from app.database.models.notification import Penalty

pytestmark = pytest.mark.anyio

URL = "/api/v1/reservations"
TZ = ZoneInfo("Europe/Bucharest")
DAY = date.today() + timedelta(days=7)


def at(hhmm: str) -> datetime:
    return datetime.combine(DAY, time.fromisoformat(hhmm), TZ)


def body(lab, start="10:00", end="12:00", participants=3, **fields) -> dict:
    return {
        "laboratory_id": str(lab.id),
        "start_at": at(start).isoformat(),
        "end_at": at(end).isoformat(),
        "participants": participants,
        **fields,
    }


@pytest.fixture
async def student(make_account):
    return await make_account(UserRole.STUDENT)


@pytest.fixture
async def lab(make_laboratory):
    return await make_laboratory()


@pytest.fixture
def give_penalty(session_maker):
    async def give(user, valid_from: date, valid_until: date) -> None:
        async with session_maker() as session:
            session.add(
                Penalty(
                    user_id=user.id,
                    reason="Anulare cu mai puțin de 24 h înainte",
                    valid_from=valid_from,
                    valid_until=valid_until,
                )
            )
            await session.commit()

    return give


async def test_student_request_is_created_as_pending(client, student, lab):
    response = await client.post(
        URL, json=body(lab, purpose="Proiect de echipă"), headers=student[1]
    )

    assert response.status_code == 201
    data = response.json()
    assert data["status"] == ReservationStatus.PENDING
    assert data["user_id"] == str(student[0].id)
    assert data["purpose"] == "Proiect de echipă"
    assert data["reviewed_by"] is None


async def test_request_shows_up_in_the_review_list(client, student, lab, make_user):
    created = await client.post(URL, json=body(lab), headers=student[1])
    professor = await make_user(UserRole.PROFESSOR)

    response = await client.get(
        URL, params={"scope": "toReview", "status": "PENDING"}, headers=professor
    )

    assert [i["id"] for i in response.json()["items"]] == [created.json()["id"]]


async def test_request_for_one_person_is_422(client, student, lab):
    response = await client.post(
        URL, json=body(lab, participants=1), headers=student[1]
    )

    assert response.status_code == 422
    assert "at least 2 participants" in response.json()["detail"]


async def test_two_people_is_enough(client, student, lab):
    response = await client.post(
        URL, json=body(lab, participants=2), headers=student[1]
    )

    assert response.status_code == 201


async def test_student_requests_follow_the_booking_rules(client, student, lab):
    misaligned = await client.post(URL, json=body(lab, "10:15"), headers=student[1])
    out_of_hours = await client.post(
        URL, json=body(lab, "19:00", "21:00"), headers=student[1]
    )
    too_many = await client.post(
        URL, json=body(lab, participants=lab.capacity + 1), headers=student[1]
    )

    assert misaligned.status_code == 422
    assert out_of_hours.status_code == 422
    assert too_many.status_code == 422


async def test_student_with_active_penalty_is_403(client, student, lab, give_penalty):
    today = date.today()
    await give_penalty(student[0], today - timedelta(days=2), today + timedelta(days=5))

    response = await client.post(URL, json=body(lab), headers=student[1])

    assert response.status_code == 403
    assert response.json()["detail"] == "ACTIVE_PENALTY"


async def test_penalty_ending_today_still_applies(client, student, lab, give_penalty):
    today = date.today()
    await give_penalty(student[0], today - timedelta(days=7), today)

    response = await client.post(URL, json=body(lab), headers=student[1])

    assert response.status_code == 403


@pytest.mark.parametrize(
    ("starts", "ends"), [(-14, -1), (1, 7)], ids=["expired", "not-started"]
)
async def test_penalty_outside_its_dates_does_not_block(
    client, student, lab, give_penalty, starts, ends
):
    today = date.today()
    await give_penalty(
        student[0], today + timedelta(days=starts), today + timedelta(days=ends)
    )

    response = await client.post(URL, json=body(lab), headers=student[1])

    assert response.status_code == 201


async def test_another_students_penalty_does_not_block(
    client, student, lab, make_account, give_penalty
):
    other, _ = await make_account(UserRole.STUDENT)
    today = date.today()
    await give_penalty(other, today, today + timedelta(days=7))

    response = await client.post(URL, json=body(lab), headers=student[1])

    assert response.status_code == 201


async def test_pending_requests_do_not_block_the_slot(
    client, student, lab, make_account
):
    _, other_student = await make_account(UserRole.STUDENT)

    first = await client.post(URL, json=body(lab, "10:00", "12:00"), headers=student[1])
    second = await client.post(
        URL, json=body(lab, "11:00", "13:00"), headers=other_student
    )

    assert first.status_code == 201
    assert second.status_code == 201


async def test_request_for_a_slot_already_booked_is_409(
    client, student, lab, make_user
):
    professor = await make_user(UserRole.PROFESSOR)
    booked = await client.post(
        URL, json=body(lab, "10:00", "12:00", participants=10), headers=professor
    )
    assert booked.status_code == 201

    response = await client.post(
        URL, json=body(lab, "11:30", "13:00"), headers=student[1]
    )

    assert response.status_code == 409
    assert response.json()["detail"] == "RESERVATION_OVERLAP"


async def test_request_next_to_a_booking_is_fine(client, student, lab, make_user):
    professor = await make_user(UserRole.PROFESSOR)
    await client.post(URL, json=body(lab, "10:00", "12:00"), headers=professor)

    response = await client.post(
        URL, json=body(lab, "12:00", "13:00"), headers=student[1]
    )

    assert response.status_code == 201


async def test_approving_one_of_two_overlapping_requests_blocks_the_other(
    client, student, lab, make_account, make_user
):
    _, other_student = await make_account(UserRole.STUDENT)
    professor = await make_user(UserRole.PROFESSOR)
    first = await client.post(URL, json=body(lab, "10:00", "12:00"), headers=student[1])
    second = await client.post(
        URL, json=body(lab, "11:00", "13:00"), headers=other_student
    )

    approved = await client.post(
        f"{URL}/{first.json()['id']}/approve", headers=professor
    )
    blocked = await client.post(
        f"{URL}/{second.json()['id']}/approve", headers=professor
    )

    assert approved.status_code == 200
    assert blocked.status_code == 409
    assert blocked.json()["detail"] == "RESERVATION_OVERLAP"
