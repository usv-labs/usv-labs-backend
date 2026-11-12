import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Annotated

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.core.security import InvalidTokenError, TokenType, auth_handler
from app.database.db import SessionDep
from app.database.models.session import UserSession
from app.database.models.user import User

bearer_scheme = HTTPBearer()

_UNAUTHORIZED = HTTPException(
    status_code=status.HTTP_401_UNAUTHORIZED,
    detail="Invalid or expired token",
    headers={"WWW-Authenticate": "Bearer"},
)


@dataclass
class CurrentUser:
    user: User
    session_id: uuid.UUID


async def get_current_user(
    session: SessionDep,
    credentials: Annotated[HTTPAuthorizationCredentials, Depends(bearer_scheme)],
) -> CurrentUser:
    try:
        payload = auth_handler.decode_token(credentials.credentials, TokenType.ACCESS)
        user_id = uuid.UUID(payload["sub"])
        session_id = uuid.UUID(payload["sid"])
    except (InvalidTokenError, KeyError, ValueError) as exc:
        raise _UNAUTHORIZED from exc

    user_session = await session.get(UserSession, session_id)
    if (
        user_session is None
        or user_session.revoked_at is not None
        or user_session.expires_at < datetime.now(UTC)
    ):
        raise _UNAUTHORIZED

    user = await session.get(User, user_id)
    if user is None or not user.is_active:
        raise _UNAUTHORIZED

    return CurrentUser(user=user, session_id=session_id)


CurrentUserDep = Annotated[CurrentUser, Depends(get_current_user)]
