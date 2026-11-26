"""Database fixtures shared by the API tests.

The API tests need a real Postgres (e.g. the no-overlap rule is an EXCLUDE
constraint, which only the database can check). They run against
TEST_DATABASE_URL (a throwaway database: every table is dropped and recreated)
and are skipped when it is not set, so `pytest` never touches the dev database
from `.env`.

    export TEST_DATABASE_URL=postgresql+asyncpg://postgres:postgres@localhost:5433/usv_labs_test
    uv run pytest
"""

import asyncio
import os
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime, time, timedelta

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.core.enums import ReservationStatus, UserRole
from app.core.rate_limit import limiter
from app.core.security import auth_handler
from app.database.db import get_session
from app.database.models import Model
from app.database.models.laboratory import Laboratory
from app.database.models.reservation import Reservation
from app.database.models.session import UserSession
from app.database.models.user import User
from app.main import app

TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL")


@pytest.fixture(scope="session")
def database_url() -> str:
    if not TEST_DATABASE_URL:
        pytest.skip("TEST_DATABASE_URL is not set (needs a throwaway Postgres DB)")

    async def recreate_schema() -> None:
        engine = create_async_engine(TEST_DATABASE_URL, poolclass=NullPool)
        async with engine.begin() as conn:
            await conn.execute(text("CREATE EXTENSION IF NOT EXISTS btree_gist"))
            await conn.execute(text("CREATE EXTENSION IF NOT EXISTS pg_trgm"))
            await conn.execute(text("CREATE EXTENSION IF NOT EXISTS unaccent"))
            await conn.run_sync(Model.metadata.drop_all)
            await conn.run_sync(Model.metadata.create_all)
        await engine.dispose()

    asyncio.run(recreate_schema())
    return TEST_DATABASE_URL


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture
async def session_maker(database_url: str) -> AsyncIterator[async_sessionmaker]:
    engine = create_async_engine(database_url, poolclass=NullPool)
    async with engine.begin() as conn:  # every test starts from empty tables
        tables = ", ".join(t.name for t in Model.metadata.sorted_tables)
        await conn.execute(text(f"TRUNCATE {tables} CASCADE"))
    yield async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)
    await engine.dispose()


@pytest.fixture
async def client(session_maker: async_sessionmaker) -> AsyncIterator[AsyncClient]:
    # a new session per request, like the real dependency: concurrent requests
    # must not share one AsyncSession
    async def test_session() -> AsyncIterator[AsyncSession]:
        async with session_maker() as session:
            yield session

    app.dependency_overrides[get_session] = test_session
    limiter.reset()  # /auth/login allows 20 requests per minute per IP
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        yield client
    app.dependency_overrides.pop(get_session, None)


@pytest.fixture
def make_account(session_maker: async_sessionmaker):
    """Create a user with a live device session; returns it and its auth headers.

    Pass `password` for an account that can also log in via POST /auth/login.
    """

    async def make(
        role: UserRole, password: str | None = None
    ) -> tuple[User, dict[str, str]]:
        async with session_maker() as session:
            user = User(
                username=f"{role.lower()}-{uuid.uuid4().hex[:8]}",
                email=f"{uuid.uuid4().hex[:8]}@usv.ro",
                display_name=f"Test {role.lower()}",
                role=role,
                hashed_password=(
                    auth_handler.hash_password(password) if password else None
                ),
            )
            session.add(user)
            await session.flush()
            now = datetime.now(UTC)
            device = UserSession(
                user_id=user.id, last_used_at=now, expires_at=now + timedelta(days=1)
            )
            session.add(device)
            await session.commit()
            token = auth_handler.create_access_token(user.id, device.id)
        return user, {"Authorization": f"Bearer {token}"}

    return make


@pytest.fixture
def make_user(make_account):
    """Create a user with a live device session; returns its auth headers."""

    async def make(role: UserRole) -> dict[str, str]:
        _user, headers = await make_account(role)
        return headers

    return make


@pytest.fixture
def make_reservation(session_maker: async_sessionmaker):
    """Insert a reservation row directly (e.g. a student's PENDING request)."""

    async def make(
        laboratory: Laboratory,
        user: User,
        start_at: datetime,
        end_at: datetime,
        status: ReservationStatus = ReservationStatus.PENDING,
        **fields,
    ) -> Reservation:
        async with session_maker() as session:
            reservation = Reservation(
                laboratory_id=laboratory.id,
                user_id=user.id,
                start_at=start_at,
                end_at=end_at,
                participants=fields.pop("participants", 3),
                status=status,
                **fields,
            )
            session.add(reservation)
            await session.commit()
        return reservation

    return make


@pytest.fixture
def make_laboratory(session_maker: async_sessionmaker):
    async def make(**fields) -> Laboratory:
        defaults = {
            "code": f"LAB-{uuid.uuid4().hex[:6]}",
            "name": "Laborator de test",
            "building": "C",
            "room": "C101",
            "capacity": 20,
            "open_time": time(8, 0),
            "close_time": time(20, 0),
        }
        async with session_maker() as session:
            laboratory = Laboratory(**{**defaults, **fields})
            session.add(laboratory)
            await session.commit()
        return laboratory

    return make
