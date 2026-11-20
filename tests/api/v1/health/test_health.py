import pytest

pytestmark = pytest.mark.anyio


async def test_health_reports_backend_and_database_up(client):
    response = await client.get("/api/v1/health")

    assert response.status_code == 200
    assert response.json() == {"backend": "up", "database": "up"}
