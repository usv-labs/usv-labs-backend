# CLAUDE.md

Backend for Research Resource Manager (USV lab booking), built on a FastAPI starter
(async SQLAlchemy + Postgres, Alembic, JWT auth with device sessions, structlog,
slowapi rate limiting). Domain schema mirrors the ERD in ../../lab5/.

## Commands

```bash
uv sync                                          # install deps
docker compose up -d                             # start Postgres 17 (host port 5433)
uv run alembic upgrade head                      # apply migrations
uv run python -m scripts.seed --reset            # mock data; password parola-dev-123
uv run uvicorn app.main:app --reload             # run the API (http://localhost:8000/docs)
uv run pytest                                    # run the tests

uv run alembic revision --autogenerate -m "..."  # new migration after model changes
uv run ruff check . --fix && uv run ruff format .

docker build -t usv-labs .                       # production image (uv multi-stage, non-root)
```

Config comes from `.env` (copy `.env.example`); definitions live in
[app/core/settings.py](app/core/settings.py).

## Where to go

| Concern | Location |
|---|---|
| App wiring (middleware, routers, CORS) | [app/main.py](app/main.py) |
| Settings / env vars | [app/core/settings.py](app/core/settings.py) |
| JWT + password hashing | [app/core/security.py](app/core/security.py) |
| Auth endpoints & flow | [app/api/v1/auth/](app/api/v1/auth/) |
| `CurrentUserDep` (protect a route) | [app/api/v1/auth/dependencies.py](app/api/v1/auth/dependencies.py) |
| Rate limiting | [app/core/rate_limit.py](app/core/rate_limit.py) |
| Pagination helpers (`Page`, `paginate`) | [app/utils/pagination.py](app/utils/pagination.py) |
| Engine, `SessionDep`, declarative `Base` | [app/database/db.py](app/database/db.py) |
| Models | [app/database/models/](app/database/models/) |
| Domain enums (roles, statuses) | [app/core/enums.py](app/core/enums.py) |
| Mock data | [scripts/seed.py](scripts/seed.py) |
| Logging setup / request-id middleware | [app/core/logging.py](app/core/logging.py), [app/core/middleware.py](app/core/middleware.py) |

## Conventions

- **`core/` vs `utils/`**: `core/` is app infrastructure wired at startup
  (settings, security, logging, middleware, rate limiting); `utils/` is generic,
  standalone helpers any layer can import (pagination, SQL helpers).
- **Feature folders**: each feature is `app/api/v1/<feature>/` with `router.py`,
  `schemas.py`, `service.py`. Register the router in
  [app/api/v1/__init__.py](app/api/v1/__init__.py). `users/` is the reference
  example (paginated + searchable list, get-by-id, `/me`).
- **Services** are plain classes taking `SessionDep`, exposed as an
  `Annotated[..., Depends(...)]` alias (e.g. `UsersServiceDep`). Routers stay thin;
  services return Pydantic response schemas and raise `HTTPException` themselves.
- **Models** inherit `Base`, which provides UUID `id`, `created_at`, `updated_at`;
  pure link tables with a composite PK inherit `AssociationBase`. Table names are
  plural (ERD) and set explicitly with `__tablename__`. Constraint names come from
  the naming convention on `Model.metadata`; PG enum types live in
  `models/_types.py`. Import every new model in
  `app/database/models/__init__.py` or Alembic autogenerate won't see it.
- **Auth**: protect routes with `CurrentUserDep` (gives `.user` and `.session_id`).
  Access tokens are short-lived JWTs; refresh tokens map to a `UserSession` row
  (revocable per device).
- **Pagination**: take `pagination: PaginationDep` in the router, build a `Select`,
  call `paginate(session, statement, params)`, return `Page.create(...)` with
  `response_model=Page[YourSchema]`. Escape user input in `ilike` patterns with
  `escape_like` from [app/utils/sql.py](app/utils/sql.py).

## Gotchas

- Endpoints decorated with `@limiter.limit(...)` **must** declare `request: Request`
  and `response: Response` parameters even if unused — slowapi injects/reads them;
  omitting them raises at runtime, not import time.
- Rate limiting is in-memory — per-process only; swap to Redis storage for
  multi-worker deployments.
- `alembic/versions/` is excluded from ruff — don't hand-polish migrations.
- Autogenerate can't see the `btree_gist` extension, table renames or shared enum
  types: check every generated migration (see the `lab booking schema` revision).
- Reservation overlap is a DB `EXCLUDE` constraint on APPROVED rows only; inserting
  an overlapping approved booking raises `IntegrityError` — handle it in services.
- Route order matters: `/users/me` is declared before `/users/{user_id}`.

## Git

- Commit messages start with the Jira key from the branch name, then follow
  Conventional Commits: `<JIRA-KEY> <type>(<scope>): <description>`, e.g.
  `KAN-64 feat(reservations): list the current user's own reservations`;
  types `feat` / `fix` / `refactor` / `docs` / `test` / `chore`, scope = feature
  folder (`auth`, `users`, `laboratories`, `db`), description in English,
  imperative, lowercase, no trailing period. Details in README → Git workflow.
- Branches are named after the Jira task: `<JIRA-KEY>-<short-description>`.
- Never add `Co-Authored-By: Claude ...` or any other AI attribution line to commit
  messages or pull request descriptions.
