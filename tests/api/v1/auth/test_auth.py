import pytest

from app.core.enums import UserRole

pytestmark = pytest.mark.anyio

PASSWORD = "parola-test-123"


@pytest.fixture
async def student(make_account):
    user, _headers = await make_account(UserRole.STUDENT, password=PASSWORD)
    return user


async def login(client, identifier: str, password: str = PASSWORD):
    return await client.post(
        "/api/v1/auth/login", json={"identifier": identifier, "password": password}
    )


def bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


async def test_protected_route_without_token_is_401(client):
    response = await client.get("/api/v1/users/me")

    assert response.status_code == 401


async def test_protected_route_with_invalid_token_is_401(client):
    response = await client.get("/api/v1/users/me", headers=bearer("not-a-jwt"))

    assert response.status_code == 401


async def test_route_for_another_role_is_403(client, make_user):
    student = await make_user(UserRole.STUDENT)

    response = await client.delete(
        "/api/v1/laboratories/00000000-0000-0000-0000-000000000000", headers=student
    )

    assert response.status_code == 403


@pytest.mark.parametrize("field", ["username", "email"])
async def test_login_with_username_or_email(client, student, field):
    response = await login(client, getattr(student, field))

    assert response.status_code == 200
    data = response.json()
    assert data["access_token"]
    assert data["refresh_token"]
    assert data["user"]["id"] == str(student.id)


async def test_login_with_wrong_password_is_401(client, student):
    response = await login(client, student.username, "parola-gresita")

    assert response.status_code == 401
    assert "access_token" not in response.json()


async def test_login_with_unknown_user_is_401(client):
    response = await login(client, "nu-exista")

    assert response.status_code == 401


async def test_users_me_returns_the_current_user(client, make_account):
    user, headers = await make_account(UserRole.PROFESSOR)

    response = await client.get("/api/v1/users/me", headers=headers)

    assert response.status_code == 200
    data = response.json()
    assert data["id"] == str(user.id)
    assert data["username"] == user.username
    assert data["role"] == UserRole.PROFESSOR


async def test_logout_invalidates_the_session(client, student):
    tokens = (await login(client, student.username)).json()
    me = await client.get("/api/v1/users/me", headers=bearer(tokens["access_token"]))
    assert me.status_code == 200

    response = await client.post(
        "/api/v1/auth/logout", json={"refresh_token": tokens["refresh_token"]}
    )
    assert response.status_code == 204

    # the access token has not expired yet, but its session is revoked
    me = await client.get("/api/v1/users/me", headers=bearer(tokens["access_token"]))
    assert me.status_code == 401
    refresh = await client.post(
        "/api/v1/auth/refresh", json={"refresh_token": tokens["refresh_token"]}
    )
    assert refresh.status_code == 401
