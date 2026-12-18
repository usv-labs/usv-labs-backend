import uuid

import pytest

from app.core.enums import UserRole
from app.database.models.laboratory import Equipment, LaboratoryEquipment

pytestmark = pytest.mark.anyio

URL = "/api/v1/laboratories"


@pytest.fixture
async def student(make_user):
    return await make_user(UserRole.STUDENT)


@pytest.fixture
async def catalog(make_laboratory, session_maker):
    """Four labs in two buildings and the equipment of each:

    C201 Robotică   Corp C, 20 seats: robot arm, PC
    C202 Rețele     Corp C, 28 seats: router, PC
    C203 Electronică Corp C, 12 seats: PC
    D101 Calcul     Corp D, 30 seats: robot arm, router, PC
    """
    labs = {
        "C201": await make_laboratory(
            code="C201", name="Laborator Robotică", building="Corp C", capacity=20
        ),
        "C202": await make_laboratory(
            code="C202", name="Laborator Rețele", building="Corp C", capacity=28
        ),
        "C203": await make_laboratory(
            code="C203", name="Laborator Electronică", building="Corp C", capacity=12
        ),
        "D101": await make_laboratory(
            code="D101", name="Laborator Calcul", building="Corp D", capacity=30
        ),
    }
    async with session_maker() as session:
        equipment = {
            "arm": Equipment(name="Braț robotic"),
            "router": Equipment(name="Router"),
            "pc": Equipment(name="Calculator"),
            "unused": Equipment(name="Microscop"),
        }
        session.add_all(equipment.values())
        await session.flush()
        has = {
            "C201": ["arm", "pc"],
            "C202": ["router", "pc"],
            "C203": ["pc"],
            "D101": ["arm", "router", "pc"],
        }
        session.add_all(
            LaboratoryEquipment(
                laboratory_id=labs[code].id,
                equipment_id=equipment[item].id,
                quantity=2,
            )
            for code, items in has.items()
            for item in items
        )
        await session.commit()
    return {name: str(item.id) for name, item in equipment.items()}


async def codes(client, headers, **params) -> list[str]:
    response = await client.get(URL, headers=headers, params=params)
    assert response.status_code == 200, response.text
    return sorted(lab["code"] for lab in response.json()["items"])


async def test_search_matches_the_building(client, student, catalog):
    assert await codes(client, student, search="Corp C") == ["C201", "C202", "C203"]
    assert await codes(client, student, search="corp d") == ["D101"]


@pytest.mark.parametrize(
    ("min_capacity", "expected"),
    [
        (1, ["C201", "C202", "C203", "D101"]),
        (20, ["C201", "C202", "D101"]),  # inclusive
        (29, ["D101"]),
        (31, []),
    ],
)
async def test_filter_by_min_capacity(client, student, catalog, min_capacity, expected):
    assert await codes(client, student, min_capacity=min_capacity) == expected


@pytest.mark.parametrize("min_capacity", [0, -1, 40000, "many"])
async def test_invalid_min_capacity_is_422(client, student, min_capacity):
    response = await client.get(
        URL, headers=student, params={"min_capacity": min_capacity}
    )

    assert response.status_code == 422


async def test_filter_by_one_equipment(client, student, catalog):
    assert await codes(client, student, equipment_id=catalog["arm"]) == [
        "C201",
        "D101",
    ]
    assert await codes(client, student, equipment_id=catalog["unused"]) == []


async def test_filter_by_two_equipment_needs_both(client, student, catalog):
    both = [catalog["arm"], catalog["router"]]

    assert await codes(client, student, equipment_id=both) == ["D101"]


async def test_repeated_equipment_counts_once(client, student, catalog):
    twice = [catalog["router"], catalog["router"]]

    assert await codes(client, student, equipment_id=twice) == ["C202", "D101"]


async def test_unknown_equipment_matches_nothing(client, student, catalog):
    assert await codes(client, student, equipment_id=str(uuid.uuid4())) == []


async def test_invalid_equipment_id_is_422(client, student):
    response = await client.get(URL, headers=student, params={"equipment_id": "pc"})

    assert response.status_code == 422


async def test_filters_combine_with_each_other(client, student, catalog):
    assert await codes(
        client, student, min_capacity=25, equipment_id=catalog["router"]
    ) == ["C202", "D101"]
    assert await codes(
        client, student, min_capacity=25, equipment_id=catalog["arm"]
    ) == ["D101"]


async def test_filters_combine_with_search(client, student, catalog):
    # the KAN-106 scenario: "Corp C", at least 20 seats, one equipment
    assert await codes(
        client, student, search="Corp C", min_capacity=20, equipment_id=catalog["pc"]
    ) == ["C201", "C202"]
    # a typo in the name still finds it, and the filters still apply
    assert await codes(
        client, student, search="robtica", equipment_id=catalog["arm"]
    ) == ["C201"]
    assert await codes(client, student, search="robtica", min_capacity=25) == []


async def test_filters_combine_with_pagination(client, student, catalog):
    params = {"equipment_id": catalog["pc"], "min_capacity": 20, "page_size": 2}

    first = await client.get(URL, headers=student, params=params)
    second = await client.get(URL, headers=student, params={**params, "page": 2})

    assert first.json()["total"] == 3
    assert first.json()["pages"] == 2
    seen = [lab["code"] for page in (first, second) for lab in page.json()["items"]]
    assert sorted(seen) == ["C201", "C202", "D101"]


async def test_filters_skip_inactive_laboratories(
    client, student, catalog, make_laboratory
):
    await make_laboratory(code="C299", building="Corp C", capacity=50, is_active=False)

    assert await codes(client, student, min_capacity=40) == []
