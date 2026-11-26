import uuid

import pytest

from app.core.enums import UserRole
from app.database.models.laboratory import Equipment, LaboratoryEquipment

pytestmark = pytest.mark.anyio

URL = "/api/v1/laboratories"


@pytest.fixture
async def student(make_user):
    return await make_user(UserRole.STUDENT)


async def codes(client, headers, **params) -> list[str]:
    response = await client.get(URL, headers=headers, params=params)
    assert response.status_code == 200
    return sorted(lab["code"] for lab in response.json()["items"])


async def test_list_requires_login(client):
    response = await client.get(URL)

    assert response.status_code == 401


async def test_list_returns_only_active_laboratories(client, student, make_laboratory):
    await make_laboratory(code="C201")
    await make_laboratory(code="C202")
    await make_laboratory(code="C203", is_active=False)

    assert await codes(client, student) == ["C201", "C202"]


@pytest.mark.parametrize(
    ("search", "expected"),
    [
        ("c20", ["C201", "C202"]),  # code, case-insensitive
        ("REȚELE", ["C201"]),  # name, case-insensitive
        ("robot", ["D101"]),
        ("%", []),  # LIKE wildcards are matched literally
        ("nimic", []),
        # typo / diacritics tolerant (pg_trgm word_similarity + unaccent)
        ("robtica", ["D101"]),
        ("retele", ["C201"]),
        ("baze de dte", ["C202"]),
        ("rb", []),  # under 3 characters: ILIKE only, no fuzzy match
    ],
)
async def test_list_search_matches_code_or_name(
    client, student, make_laboratory, search, expected
):
    await make_laboratory(code="C201", name="Laborator Rețele")
    await make_laboratory(code="C202", name="Laborator Baze de date")
    await make_laboratory(code="D101", name="Laborator Robotică")
    # an inactive lab stays hidden even when it matches
    await make_laboratory(code="C209", name="Laborator Rețele vechi", is_active=False)

    assert await codes(client, student, search=search) == expected


async def test_list_search_orders_by_similarity_then_code(
    client, student, make_laboratory
):
    await make_laboratory(code="A100", name="Laborator Microbiologie")
    await make_laboratory(code="B200", name="Laborator Biologie Celulară")
    await make_laboratory(code="C300", name="Laborator Biologie Vegetală")

    response = await client.get(URL, headers=student, params={"search": "biologie"})

    assert response.status_code == 200
    # exact word matches first (tied, so by code), then the partial match
    assert [lab["code"] for lab in response.json()["items"]] == [
        "B200",
        "C300",
        "A100",
    ]


async def test_list_is_paginated(client, student, make_laboratory):
    for number in range(1, 6):
        await make_laboratory(code=f"C20{number}")

    first = await client.get(URL, headers=student, params={"page_size": 2})
    last = await client.get(URL, headers=student, params={"page_size": 2, "page": 3})

    assert first.status_code == last.status_code == 200
    assert first.json()["total"] == 5
    assert first.json()["pages"] == 3
    assert len(first.json()["items"]) == 2
    assert len(last.json()["items"]) == 1
    seen = {lab["id"] for page in (first, last) for lab in page.json()["items"]}
    assert len(seen) == 3  # no laboratory repeats across pages


@pytest.mark.parametrize("params", [{"page": 0}, {"page_size": 101}])
async def test_list_rejects_invalid_pagination(client, student, params):
    response = await client.get(URL, headers=student, params=params)

    assert response.status_code == 422


async def test_get_returns_the_laboratory(client, student, make_laboratory):
    laboratory = await make_laboratory(code="C201")

    response = await client.get(f"{URL}/{laboratory.id}", headers=student)

    assert response.status_code == 200
    assert response.json()["code"] == "C201"


async def test_get_unknown_id_is_404(client, student):
    response = await client.get(f"{URL}/{uuid.uuid4()}", headers=student)

    assert response.status_code == 404


async def test_get_inactive_laboratory_is_404(client, student, make_laboratory):
    laboratory = await make_laboratory(is_active=False)

    response = await client.get(f"{URL}/{laboratory.id}", headers=student)

    assert response.status_code == 404


async def test_get_lists_the_equipment_with_quantities(
    client, student, make_laboratory, session_maker
):
    laboratory = await make_laboratory(code="C201")
    other = await make_laboratory(code="C202")
    async with session_maker() as session:
        pcs = Equipment(name="Calculator", description="PC cu Linux")
        routers = Equipment(name="Router Cisco")
        arduinos = Equipment(name="Arduino")
        projector = Equipment(name="Proiector")
        session.add_all([pcs, routers, arduinos, projector])
        await session.flush()
        session.add_all(
            [
                LaboratoryEquipment(
                    laboratory_id=laboratory.id, equipment_id=pcs.id, quantity=24
                ),
                LaboratoryEquipment(
                    laboratory_id=laboratory.id, equipment_id=routers.id, quantity=4
                ),
                LaboratoryEquipment(
                    laboratory_id=laboratory.id, equipment_id=arduinos.id, quantity=2
                ),
                # another lab's equipment must not show up
                LaboratoryEquipment(
                    laboratory_id=other.id, equipment_id=projector.id, quantity=1
                ),
            ]
        )
        await session.commit()

    response = await client.get(f"{URL}/{laboratory.id}", headers=student)

    assert response.status_code == 200
    equipment = response.json()["equipment"]
    # sorted by name (not by quantity), each with the equipment's id
    assert [(item["id"], item["name"], item["quantity"]) for item in equipment] == [
        (str(arduinos.id), "Arduino", 2),
        (str(pcs.id), "Calculator", 24),
        (str(routers.id), "Router Cisco", 4),
    ]
    assert equipment[1]["description"] == "PC cu Linux"


async def test_get_laboratory_without_equipment(client, student, make_laboratory):
    laboratory = await make_laboratory()

    response = await client.get(f"{URL}/{laboratory.id}", headers=student)

    assert response.status_code == 200
    assert response.json()["equipment"] == []


async def test_list_does_not_include_equipment(client, student, make_laboratory):
    await make_laboratory()

    response = await client.get(URL, headers=student)

    assert "equipment" not in response.json()["items"][0]
