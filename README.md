# usv-labs

Backend for **Research Resource Manager** – booking the USV laboratories
(Echipa 4 | 3144a). Built on a FastAPI starter: async SQLAlchemy + Postgres,
Alembic migrations, structured logging, and JWT auth with per-device sessions.

## Stack

- [FastAPI](https://fastapi.tiangolo.com/) (async)
- [SQLAlchemy 2.0](https://www.sqlalchemy.org/) (async engine, `asyncpg`)
- [Alembic](https://alembic.sqlalchemy.org/) for migrations
- [Postgres](https://www.postgresql.org/) 17 (via Docker Compose)
- [Pydantic Settings](https://docs.pydantic.dev/latest/concepts/pydantic_settings/) for config
- [structlog](https://www.structlog.org/) for logging
- [argon2](https://argon2-cffi.readthedocs.io/) for password hashing, [PyJWT](https://pyjwt.readthedocs.io/) for tokens
- [slowapi](https://github.com/laurentS/slowapi) for rate limiting
- [ruff](https://docs.astral.sh/ruff/) + [pre-commit](https://pre-commit.com/) for linting/formatting
- [uv](https://docs.astral.sh/uv/) for dependency management

## Prerequisites

- Python 3.14+ (see `.python-version`)
- [uv](https://docs.astral.sh/uv/getting-started/installation/)
- Docker Desktop (or any local Postgres 17 instance)

## Getting started

```bash
# 1. Install dependencies
uv sync

# 1a. (optional) install the pre-commit git hook — lints/formats on every commit
uv run pre-commit install

# 2. Configure environment
cp .env.example .env
# edit .env — at minimum, set a real JWT_SECRET_KEY for anything beyond local dev

# 3. Start Postgres (host port 5433)
docker compose up -d

# 4. Apply migrations
uv run alembic upgrade head

# 4a. Fill it with mock data (labs, users, reservations in every status, ...)
uv run python -m scripts.seed --reset

# 5. Run the app
uv run uvicorn app.main:app --reload
```

The API is now at `http://localhost:8000`, interactive docs at
`http://localhost:8000/docs`.

## Database

The schema (12 tables) matches the ERD in `lab5/ERD_Research_Resource_Manager.png`,
plus the auth columns on `users` and the `user_sessions` table. Alembic
migrations are the source of truth; `lab5/database/` is the earlier SQL-only
snapshot.

Rules enforced by the database itself:

- two `APPROVED` reservations of the same lab can't overlap
  (`reservations_no_overlap`, an `EXCLUDE USING gist` constraint, needs `btree_gist`);
- reservations, labs and recurring series use 30-minute slots (`:00` / `:30`);
- a `REJECTED` reservation has a reason, a `CANCELLED` one has `cancelled_at`.

Rules that depend on the role or other tables (students need at least 2
participants, the slot must fit the lab's hours, no active penalty) belong in
the service layer.

### Mock data

`uv run python -m scripts.seed --reset` wipes the app tables and inserts
fictional data with dates relative to today: 15 users (1 admin, 4 professors,
10 students), 6 labs with equipment and photos, 2 weekly series, ~40
reservations covering every status, a late-cancellation penalty,
notifications, notification preferences and waitlist entries. Without
`--reset` it refuses to run on a non-empty database.

Every seeded account logs in (`POST /api/v1/auth/login`, username or e-mail)
with the dev-only password `parola-dev-123`, e.g. `andrei.ionescu` (professor),
`mihai.rusu` (student), `admin.laboratoare` (admin).

## Environment variables

Defined in `app/core/settings.py`, loaded from `.env` (see
`.env.example`):

| Variable | Default | Notes |
|---|---|---|
| `PROJECT_NAME` | `"USV Labs API"` | Shown in `/` and the OpenAPI docs |
| `VERSION` | `"0.1.0"` | Shown in `/` and the OpenAPI docs |
| `CORS_ORIGINS` | `["http://localhost:3000", "http://localhost:8000"]` | JSON array of allowed origins |
| `DATABASE_URL` | local Postgres | Async SQLAlchemy URL (`postgresql+asyncpg://...`) |
| `JWT_SECRET_KEY` | `"change-me-in-production"` | Signs all tokens — **override this** outside local dev |
| `JWT_ALGORITHM` | `"HS256"` | |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | `15` | |
| `REFRESH_TOKEN_EXPIRE_DAYS` | `30` | Also the session's absolute lifetime |
| `LOG_LEVEL` | `"INFO"` | `DEBUG` / `INFO` / `WARNING` / `ERROR` / `CRITICAL` |
| `ENVIRONMENT` | `"dev"` | `dev` / `prod` — switches log rendering (console vs JSON) |

## Project structure

```
app/
  api/v1/            # versioned routers, one folder per feature (router/schemas/service)
    auth/             # register, login, refresh, logout, sessions/devices
    users/            # current-user profile, account deactivation
    health/           # liveness + DB readiness check
  core/               # settings, logging, security (JWT/password hashing), middleware
  utils/              # generic reusable helpers (pagination, SQL helpers)
  database/
    db.py             # engine, session, declarative Base
    models/           # SQLAlchemy models
alembic/              # migrations
scripts/seed.py       # mock data for development / demo
```

Adding a new feature follows the `auth`/`health` pattern: a folder under
`app/api/v1/<feature>/` with `router.py` (+ `schemas.py`/`service.py` as
needed), registered in `app/api/v1/__init__.py`.

## Docker image

A multi-stage `Dockerfile` (uv builder → slim runtime, non-root user) packages
the app with its migrations:

```bash
docker build -t usv-labs .

# run against the compose Postgres (from the host's point of view)
docker run --rm -p 8000:8000 \
  -e DATABASE_URL="postgresql+asyncpg://postgres:postgres@host.docker.internal:5433/postgres" \
  usv-labs

# apply migrations from the image
docker run --rm -e DATABASE_URL="..." usv-labs alembic upgrade head
```

Configuration is passed via environment variables (`.env` is excluded from
the image on purpose).

## Database migrations

```bash
# generate a migration after changing/adding a model
uv run alembic revision --autogenerate -m "describe the change"

# apply pending migrations
uv run alembic upgrade head

# roll back one migration
uv run alembic downgrade -1
```

New models must be imported in `app/database/models/__init__.py` or Alembic's
autogenerate won't see them.

## Tests

The API tests run against a real, throwaway Postgres database: every table is
dropped and recreated, so never point it at the dev database. They are
skipped when `TEST_DATABASE_URL` is not set.

```bash
# once: create the test database in the compose Postgres
docker compose exec db psql -U postgres -c "CREATE DATABASE usv_labs_test"

export TEST_DATABASE_URL=postgresql+asyncpg://postgres:postgres@localhost:5433/usv_labs_test
uv run pytest                                   # everything
uv run pytest tests/api/v1/auth                 # one folder
uv run pytest -k login                          # tests matching a name
```

Shared fixtures (HTTP `client`, `make_user` / `make_account`,
`make_laboratory`, `make_reservation`) live in `tests/conftest.py`; tests go in
`tests/api/v1/<feature>/`, mirroring `app/api/v1/`.

## Linting & formatting

[ruff](https://docs.astral.sh/ruff/) handles both linting and formatting,
configured in `pyproject.toml`. If you ran `uv run pre-commit install` above,
it runs automatically on every commit — otherwise run it manually:

```bash
uv run ruff check .          # lint
uv run ruff check . --fix    # lint, fixing what's safe to auto-fix
uv run ruff format .         # format

uv run pre-commit run --all-files   # run every configured hook once, on demand
```

Migration files under `alembic/versions/` are excluded — they're
autogenerated boilerplate, not meant to be hand-styled.

## Git workflow

- **Branches** are named after the Jira task: `<JIRA-KEY>-<short-description>`,
  e.g. `KAN-31-laboratories-crud`. Branch off an up-to-date `main`, open a pull
  request, get a review from a teammate, then merge.
- **Commits** start with the Jira key of the task (taken from the branch name,
  `KAN-64-my-reservations` → `KAN-64`), then follow
  [Conventional Commits](https://www.conventionalcommits.org/en/v1.0.0/):

  ```
  <JIRA-KEY> <type>(<optional scope>): <short description>
  ```

  On GitHub the `KAN-…` key links to the Jira task (repository autolink).

  | Type | Use for |
  |---|---|
  | `feat` | a new feature / endpoint |
  | `fix` | a bug fix |
  | `refactor` | code change that neither fixes a bug nor adds a feature |
  | `docs` | README / documentation only |
  | `test` | adding or changing tests |
  | `chore` | dependencies, config, tooling |

  Scope is the feature folder when it helps (`auth`, `users`, `laboratories`,
  `db`). Description in English, imperative, lowercase, no trailing period:

  ```
  KAN-64 feat(reservations): list the current user's own reservations
  KAN-61 feat(laboratories): add create and update endpoints
  KAN-62 test(auth): cover login, /users/me and logout
  ```

## Authentication

`POST /auth/login` returns a short-lived access token (JWT) and a refresh token.
Send the access token as `Authorization: Bearer <token>`; when it expires, call
`POST /auth/refresh`. Each refresh token belongs to a device session
(`user_sessions` table) that can be listed and revoked via `/auth/sessions`.

`POST /auth/register` and `POST /auth/login` are rate-limited to 20 requests per
minute per IP (`app/core/rate_limit.py`).

## Users

`GET /users/me` — the caller's own profile (identified by their access token).
`DELETE /users/me` — soft-delete: sets `is_active = False` and revokes every
session for the account, so existing access tokens stop working immediately.
`GET /users` — paginated listing of active users (`page`, `page_size`, plus
optional `search` matched case-insensitively against username/email/display
name). Built on the generic pagination helpers in `app/utils/pagination.py` —
use it as the reference for paginating any future listing endpoint.
`GET /users/{user_id}` — a single active user by id, `404` otherwise.

All `/users` routes require authentication.

## Health checks

`GET /api/v1/health` — returns backend + database status, `503` if the
database is unreachable. Useful for container orchestration liveness/readiness
probes.
