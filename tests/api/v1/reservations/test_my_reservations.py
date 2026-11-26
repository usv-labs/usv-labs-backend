from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

import pytest

from app.core.enums import ReservationStatus, UserRole

pytestmark = pytest.mark.anyio

URL = "/api/v1/reservations"
TZ = ZoneInfo("Europe/Bucharest")
NEXT_WEEK = date.today() + timedelta(days=7)
LAST_WEEK = date.today() - timedelta(days=7)


def at(hhmm: str, day: date = NEXT_WEEK) -> datetime:
    return datetime.combine(day, time.fromisoformat(hhmm), TZ)


@pytest.fixture
async def student(make_account):
    return await make_account(UserRole.STUDENT)


@pytest.fixture
async def lab(make_laboratory):
    return await make_laboratory(code="C201", name="Laborator Rețele")


async def mine(client, headers, period: str = "upcoming") -> list[dict]:
    response = await client.get(
        URL, headers=headers, params={"scope": "mine", "period": period}
    )
    assert response.status_code == 200
    return response.json()["items"]


async def test_upcoming_lists_my_requests_soonest_first(
    client, student, lab, make_reservation
):
    user, headers = student
    S = ReservationStatus
    later = await make_reservation(lab, user, at("14:00"), at("16:00"), S.APPROVED)
    sooner = await make_reservation(lab, user, at("08:00"), at("09:00"), S.PENDING)
    rejected = await make_reservation(
        lab, user, at("10:00"), at("11:00"), S.REJECTED, rejection_reason="Examen"
    )

    items = await mine(client, headers)

    assert [i["id"] for i in items] == [str(sooner.id), str(rejected.id), str(later.id)]
    assert items[1]["status"] == "REJECTED"
    assert items[1]["rejection_reason"] == "Examen"
    assert items[0]["laboratory"]["code"] == "C201"


async def test_past_and_cancelled_go_to_history(client, student, lab, make_reservation):
    user, headers = student
    S = ReservationStatus
    done = await make_reservation(
        lab, user, at("10:00", LAST_WEEK), at("12:00", LAST_WEEK), S.COMPLETED
    )
    cancelled = await make_reservation(
        lab, user, at("10:00"), at("11:00"), S.CANCELLED, cancelled_at=datetime.now(TZ)
    )

    assert await mine(client, headers) == []
    history = {i["id"] for i in await mine(client, headers, "past")}
    assert history == {str(done.id), str(cancelled.id)}


async def test_only_my_own_reservations(
    client, student, lab, make_account, make_reservation
):
    other, _ = await make_account(UserRole.STUDENT)
    await make_reservation(lab, other, at("10:00"), at("11:00"))

    assert await mine(client, student[1]) == []


@pytest.mark.parametrize("role", [UserRole.PROFESSOR, UserRole.ADMIN])
async def test_every_role_can_list_its_own(client, make_account, role):
    _user, headers = await make_account(role)

    assert await mine(client, headers) == []


async def test_unanswered_request_goes_to_history_as_expired(
    client, student, lab, make_reservation
):
    user, headers = student
    # the current half-hour slot (slots start on :00 / :30)
    now = datetime.now(TZ)
    slot = now.replace(minute=now.minute // 30 * 30, second=0, microsecond=0)
    # nobody answered and the slot has started: it can't be approved anymore
    started = await make_reservation(lab, user, slot, slot + timedelta(hours=1))
    over = await make_reservation(
        lab, user, at("10:00", LAST_WEEK), at("11:00", LAST_WEEK)
    )

    assert await mine(client, headers) == []
    history = await mine(client, headers, "past")
    assert {i["id"] for i in history} == {str(started.id), str(over.id)}
    assert {i["status"] for i in history} == {"EXPIRED"}


async def test_history_orders_same_start_newest_first(
    client, student, lab, make_reservation
):
    user, headers = student
    S = ReservationStatus
    start, end = at("10:00", LAST_WEEK), at("11:00", LAST_WEEK)
    first = await make_reservation(
        lab, user, start, end, S.CANCELLED, cancelled_at=start - timedelta(days=2)
    )
    second = await make_reservation(
        lab, user, start, end, S.CANCELLED, cancelled_at=start - timedelta(days=1)
    )

    history = await mine(client, headers, "past")

    # same start_at: the one created later comes first, on every request
    assert [i["id"] for i in history] == [str(second.id), str(first.id)]
