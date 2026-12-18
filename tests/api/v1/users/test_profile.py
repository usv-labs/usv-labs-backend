from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import select

from app.core.enums import NotificationType, UserRole
from app.database.models.notification import Notification, NotificationPreference

pytestmark = pytest.mark.anyio

ME = "/api/v1/users/me"
PREFERENCES = "/api/v1/users/me/notification-preferences"
TZ = ZoneInfo("Europe/Bucharest")
DAY = date.today() + timedelta(days=7)
ALL_ON = [{"type": type_.value, "enabled": True} for type_ in NotificationType]


@pytest.fixture
async def student(make_account):
    return await make_account(UserRole.STUDENT)


@pytest.fixture
async def professor(make_account):
    return await make_account(UserRole.PROFESSOR)


def enabled(body) -> dict[str, bool]:
    return {item["type"]: item["enabled"] for item in body}


# --- GET / PATCH /users/me ---------------------------------------------------


async def test_get_me_returns_my_profile(client, student):
    response = await client.get(ME, headers=student[1])

    assert response.status_code == 200
    assert response.json()["username"] == student[0].username
    assert response.json()["display_name"] == "Test student"


async def test_patch_me_changes_the_display_name(client, student):
    response = await client.patch(
        ME, headers=student[1], json={"display_name": "  Mihai Rusu  "}
    )

    assert response.status_code == 200
    assert response.json()["display_name"] == "Mihai Rusu"  # trimmed
    again = await client.get(ME, headers=student[1])
    assert again.json()["display_name"] == "Mihai Rusu"


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"display_name": ""},
        {"display_name": "   "},
        {"display_name": "x" * 101},
        {"display_name": None},
        # only the display name is editable
        {"display_name": "Ok", "role": "ADMIN"},
        {"display_name": "Ok", "email": "alt@usv.ro"},
    ],
)
async def test_patch_me_rejects_invalid_changes(client, student, payload):
    response = await client.patch(ME, headers=student[1], json=payload)

    assert response.status_code == 422
    profile = await client.get(ME, headers=student[1])
    assert profile.json()["display_name"] == "Test student"
    assert profile.json()["role"] == "STUDENT"


async def test_patch_me_changes_only_my_profile(client, student, professor):
    await client.patch(ME, headers=student[1], json={"display_name": "Nou"})

    other = await client.get(ME, headers=professor[1])
    assert other.json()["display_name"] == "Test professor"


async def test_profile_requires_login(client):
    assert (await client.get(ME)).status_code == 401
    assert (await client.patch(ME, json={"display_name": "X"})).status_code == 401


# --- GET / PUT /users/me/notification-preferences ----------------------------


async def test_preferences_are_all_on_by_default(client, student):
    response = await client.get(PREFERENCES, headers=student[1])

    assert response.status_code == 200
    assert response.json() == ALL_ON  # every type, in the enum's order


async def test_put_turns_a_type_off_and_keeps_it(client, student):
    response = await client.put(
        PREFERENCES,
        headers=student[1],
        json={
            "preferences": [
                {"type": "REQUEST_APPROVED", "enabled": False},
                {"type": "REQUEST_REJECTED", "enabled": True},
            ]
        },
    )

    assert response.status_code == 200
    expected = {item["type"]: True for item in ALL_ON} | {"REQUEST_APPROVED": False}
    assert enabled(response.json()) == expected
    stored = await client.get(PREFERENCES, headers=student[1])
    assert enabled(stored.json()) == expected


async def test_put_turns_a_type_back_on(client, student):
    off = {"preferences": [{"type": "REQUEST_REJECTED", "enabled": False}]}
    await client.put(PREFERENCES, headers=student[1], json=off)

    on = {"preferences": [{"type": "REQUEST_REJECTED", "enabled": True}]}
    response = await client.put(PREFERENCES, headers=student[1], json=on)

    assert response.json() == ALL_ON


async def test_put_resets_left_out_types_to_on(client, student):
    off = {"preferences": [{"type": "RESERVATION_CANCELLED", "enabled": False}]}
    await client.put(PREFERENCES, headers=student[1], json=off)

    response = await client.put(
        PREFERENCES, headers=student[1], json={"preferences": []}
    )

    assert response.json() == ALL_ON


@pytest.mark.parametrize(
    "payload",
    [
        {"preferences": [{"type": "UNKNOWN", "enabled": False}]},
        {"preferences": [{"type": "REQUEST_APPROVED"}]},
        {
            "preferences": [
                {"type": "REQUEST_APPROVED", "enabled": False},
                {"type": "REQUEST_APPROVED", "enabled": True},
            ]
        },
        {},
    ],
)
async def test_put_rejects_invalid_preferences(client, student, payload):
    response = await client.put(PREFERENCES, headers=student[1], json=payload)

    assert response.status_code == 422


async def test_preferences_are_per_user(client, student, professor):
    off = {"preferences": [{"type": "REQUEST_APPROVED", "enabled": False}]}
    await client.put(PREFERENCES, headers=student[1], json=off)

    other = await client.get(PREFERENCES, headers=professor[1])
    assert other.json() == ALL_ON


async def test_preferences_require_login(client):
    assert (await client.get(PREFERENCES)).status_code == 401
    assert (await client.put(PREFERENCES, json={"preferences": []})).status_code == 401


async def test_turned_off_preference_stops_that_notification(
    client, student, professor, make_laboratory, make_reservation, session_maker
):
    """The acceptance criterion: off through the API → no notification of that
    type; the other types still arrive."""
    off = {"preferences": [{"type": "REQUEST_APPROVED", "enabled": False}]}
    await client.put(PREFERENCES, headers=student[1], json=off)
    lab = await make_laboratory()

    def at(hhmm: str) -> datetime:
        return datetime.combine(DAY, time.fromisoformat(hhmm), TZ)

    approved = await make_reservation(lab, student[0], at("10:00"), at("11:00"))
    rejected = await make_reservation(lab, student[0], at("12:00"), at("13:00"))

    await client.post(
        f"/api/v1/reservations/{approved.id}/approve", headers=professor[1]
    )
    await client.post(
        f"/api/v1/reservations/{rejected.id}/reject", headers=professor[1]
    )

    async with session_maker() as session:
        types = list(
            await session.scalars(
                select(Notification.type).where(Notification.user_id == student[0].id)
            )
        )
        rows = list(
            await session.scalars(
                select(NotificationPreference).where(
                    NotificationPreference.user_id == student[0].id
                )
            )
        )
    assert types == [NotificationType.REQUEST_REJECTED]
    # only the turned-off type is stored ("no row" means on)
    assert [(row.type, row.in_app) for row in rows] == [
        (NotificationType.REQUEST_APPROVED, False)
    ]
