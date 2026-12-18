import pytest

from app.core.enums import UserRole
from app.database.models.laboratory import Equipment

pytestmark = pytest.mark.anyio

URL = "/api/v1/equipment"


async def test_equipment_requires_login(client):
    response = await client.get(URL)

    assert response.status_code == 401


async def test_equipment_lists_the_catalog_by_name(client, make_user, session_maker):
    student = await make_user(UserRole.STUDENT)
    async with session_maker() as session:
        router = Equipment(name="Router", description="Router administrabil")
        arm = Equipment(name="Braț robotic")
        osc = Equipment(name="Osciloscop")
        session.add_all([router, arm, osc])
        await session.commit()

    response = await client.get(URL, headers=student)

    assert response.status_code == 200
    assert response.json() == [
        {"id": str(arm.id), "name": "Braț robotic", "description": None},
        {"id": str(osc.id), "name": "Osciloscop", "description": None},
        {"id": str(router.id), "name": "Router", "description": "Router administrabil"},
    ]


async def test_equipment_empty_catalog(client, make_user):
    student = await make_user(UserRole.STUDENT)

    response = await client.get(URL, headers=student)

    assert response.status_code == 200
    assert response.json() == []
