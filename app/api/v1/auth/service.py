import uuid
from datetime import UTC, datetime, timedelta
from typing import Annotated

from fastapi import Depends, HTTPException, status
from sqlalchemy import select, update

from app.api.v1.auth.schemas import (
    AccessTokenResponse,
    LoginRequest,
    LogoutRequest,
    RefreshRequest,
    RegisterRequest,
    SessionResponse,
    TokenResponse,
    UserResponse,
)
from app.core.logging import logger
from app.core.security import InvalidTokenError, TokenType, auth_handler
from app.core.settings import settings
from app.database.db import SessionDep
from app.database.models.session import UserSession
from app.database.models.user import User


class AuthService:
    def __init__(self, session: SessionDep):
        self.session = session

    async def register(self, payload: RegisterRequest) -> UserResponse:
        result = await self.session.execute(
            select(User).where(
                (User.email == payload.email) | (User.username == payload.username)
            )
        )

        if result.scalar_one_or_none() is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Username or email already registered",
            )

        user = User(
            username=payload.username,
            email=payload.email,
            display_name=payload.display_name,
            hashed_password=auth_handler.hash_password(payload.password),
        )

        self.session.add(user)
        await self.session.commit()
        await self.session.refresh(user)

        logger.info("user_registered", username=user.username, email=user.email)
        return UserResponse.model_validate(user)

    async def login(
        self, payload: LoginRequest, user_agent: str | None, ip_address: str | None
    ) -> TokenResponse:
        result = await self.session.execute(
            select(User).where(
                (User.email == payload.identifier)
                | (User.username == payload.identifier)
            )
        )
        user = result.scalar_one_or_none()

        if (
            user is None
            or user.hashed_password is None
            or not auth_handler.verify_password(payload.password, user.hashed_password)
        ):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid username/email or password",
            )

        if not user.is_active:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="User is inactive",
            )

        now = datetime.now(UTC)
        user_session = UserSession(
            user_id=user.id,
            user_agent=user_agent,
            ip_address=ip_address,
            last_used_at=now,
            expires_at=now + timedelta(days=settings.REFRESH_TOKEN_EXPIRE_DAYS),
        )
        self.session.add(user_session)
        await self.session.commit()
        await self.session.refresh(user_session)

        logger.info(
            "user_logged_in", username=user.username, session_id=user_session.id
        )

        return TokenResponse(
            access_token=auth_handler.create_access_token(user.id, user_session.id),
            refresh_token=auth_handler.create_refresh_token(user_session.id),
            user=UserResponse.model_validate(user),
        )

    async def refresh_access_token(
        self, payload: RefreshRequest
    ) -> AccessTokenResponse:
        user_session = await self._get_active_session_from_token(
            payload.refresh_token, TokenType.REFRESH
        )

        user = await self.session.get(User, user_session.user_id)
        if user is None or not user.is_active:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid refresh token"
            )

        user_session.last_used_at = datetime.now(UTC)
        await self.session.commit()

        return AccessTokenResponse(
            access_token=auth_handler.create_access_token(user.id, user_session.id)
        )

    async def logout(self, payload: LogoutRequest) -> None:
        user_session = await self._get_active_session_from_token(
            payload.refresh_token, TokenType.REFRESH
        )
        user_session.revoked_at = datetime.now(UTC)
        await self.session.commit()

    async def list_sessions(
        self, user_id: uuid.UUID, current_session_id: uuid.UUID
    ) -> list[SessionResponse]:
        result = await self.session.execute(
            select(UserSession)
            .where(UserSession.user_id == user_id, UserSession.revoked_at.is_(None))
            .order_by(UserSession.last_used_at.desc())
        )
        sessions = result.scalars().all()

        return [
            SessionResponse(
                id=s.id,
                user_agent=s.user_agent,
                ip_address=s.ip_address,
                created_at=s.created_at,
                last_used_at=s.last_used_at,
                expires_at=s.expires_at,
                is_current=(s.id == current_session_id),
            )
            for s in sessions
        ]

    async def revoke_session(self, user_id: uuid.UUID, session_id: uuid.UUID) -> None:
        result = await self.session.execute(
            select(UserSession).where(
                UserSession.id == session_id, UserSession.user_id == user_id
            )
        )
        user_session = result.scalar_one_or_none()
        if user_session is None or user_session.revoked_at is not None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="Session not found"
            )

        user_session.revoked_at = datetime.now(UTC)
        await self.session.commit()

    async def revoke_other_sessions(
        self, user_id: uuid.UUID, current_session_id: uuid.UUID
    ) -> None:
        await self.session.execute(
            update(UserSession)
            .where(
                UserSession.user_id == user_id,
                UserSession.id != current_session_id,
                UserSession.revoked_at.is_(None),
            )
            .values(revoked_at=datetime.now(UTC))
        )
        await self.session.commit()

    async def _get_active_session_from_token(
        self, token: str, expected_type: TokenType
    ) -> UserSession:
        try:
            payload = auth_handler.decode_token(token, expected_type)
            session_id = uuid.UUID(payload["sid"])
        except (InvalidTokenError, KeyError, ValueError) as exc:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid or expired token",
            ) from exc

        user_session = await self.session.get(UserSession, session_id)
        now = datetime.now(UTC)
        if (
            user_session is None
            or user_session.revoked_at is not None
            or user_session.expires_at < now
        ):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid or expired token",
            )

        return user_session


def get_auth_service(session: SessionDep) -> AuthService:
    return AuthService(session)


AuthServiceDep = Annotated[AuthService, Depends(get_auth_service)]
