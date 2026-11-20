import pytest
from sqlalchemy import func, select

from app.core.enums import UserRole
from app.database.models.laboratory import Laboratory

pytestmark = pytest.mark.anyio

URL = "/api/v1/laboratories"
NOT_ADMIN = [UserRole.STUDENT, UserRole.PROFESSOR]


def new_lab(**fields) -> dict:
    return {
        "code": "C301",
        "name": "Laborator nou",
        "building": "C",
        "room": "C301",
        "capacity": 24,
        **fields,
    }


@pytest.fixture
async def admin(make_user):
    return await make_user(UserRole.ADMIN)


@pytest.fixture
async def lab(make_laboratory):
    return await make_laboratory(code="C201", name="Laborator Rețele")


async def stored(session_maker, laboratory: Laboratory) -> Laboratory:
    async with session_maker() as session:
        return await session.get(Laboratory, laboratory.id)


# ------------------------------------------------------------------ role check


@pytest.mark.parametrize("role", NOT_ADMIN)
async def test_create_is_403_for_non_admin(client, make_user, session_maker, role):
    response = await client.post(URL, json=new_lab(), headers=await make_user(role))

    assert response.status_code == 403
    async with session_maker() as session:
        assert await session.scalar(select(func.count(Laboratory.id))) == 0


@pytest.mark.parametrize("role", NOT_ADMIN)
async def test_update_is_403_for_non_admin(client, make_user, session_maker, lab, role):
    response = await client.patch(
        f"{URL}/{lab.id}", json={"name": "Schimbat"}, headers=await make_user(role)
    )

    assert response.status_code == 403
    assert (await stored(session_maker, lab)).name == "Laborator Rețele"


@pytest.mark.parametrize("role", NOT_ADMIN)
async def test_delete_is_403_for_non_admin(client, make_user, session_maker, lab, role):
    response = await client.delete(f"{URL}/{lab.id}", headers=await make_user(role))

    assert response.status_code == 403
    assert (await stored(session_maker, lab)).is_active


@pytest.mark.parametrize(
    ("method", "path"),
    [("POST", ""), ("PATCH", "/{id}"), ("DELETE", "/{id}")],
)
async def test_admin_routes_without_token_are_401(client, lab, method, path):
    response = await client.request(
        method, URL + path.format(id=lab.id), json=new_lab()
    )

    assert response.status_code == 401


# ------------------------------------------------------------------ admin


async def test_admin_creates_updates_and_deactivates(client, admin):
    created = await client.post(URL, json=new_lab(), headers=admin)
    assert created.status_code == 201
    lab_id = created.json()["id"]

    updated = await client.patch(
        f"{URL}/{lab_id}", json={"capacity": 30}, headers=admin
    )
    assert updated.status_code == 200
    assert updated.json()["capacity"] == 30

    deleted = await client.delete(f"{URL}/{lab_id}", headers=admin)
    assert deleted.status_code == 204
    assert (await client.get(f"{URL}/{lab_id}", headers=admin)).status_code == 404


@pytest.mark.parametrize(
    "body",
    [
        pytest.param({"name": "Fără cod"}, id="missing-fields"),
        pytest.param(new_lab(capacity=0), id="capacity-zero"),
        pytest.param(new_lab(code=""), id="empty-code"),
        pytest.param(new_lab(open_time="08:15"), id="not-half-hour"),
        pytest.param(
            new_lab(open_time="18:00", close_time="08:00"), id="close-before-open"
        ),
    ],
)
async def test_create_with_invalid_body_is_422(client, admin, session_maker, body):
    response = await client.post(URL, json=body, headers=admin)

    assert response.status_code == 422
    async with session_maker() as session:
        assert await session.scalar(select(func.count(Laboratory.id))) == 0


@pytest.mark.parametrize(
    "body",
    [
        pytest.param({"capacity": -1}, id="negative-capacity"),
        pytest.param({"name": None}, id="null-required-field"),
        pytest.param({"close_time": "07:00"}, id="close-before-stored-open"),
    ],
)
async def test_update_with_invalid_body_is_422(client, admin, session_maker, lab, body):
    response = await client.patch(f"{URL}/{lab.id}", json=body, headers=admin)

    assert response.status_code == 422
    unchanged = await stored(session_maker, lab)
    assert (unchanged.name, unchanged.capacity) == ("Laborator Rețele", 20)
