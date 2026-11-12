import uuid
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from typing import Any

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError

from app.core.settings import settings


class TokenType(StrEnum):
    ACCESS = "access"
    REFRESH = "refresh"


class InvalidTokenError(Exception):
    pass


class AuthHandler:
    def __init__(self):
        self._hasher = PasswordHasher()

    def hash_password(self, password: str) -> str:
        return self._hasher.hash(password)

    def verify_password(self, password: str, hashed_password: str) -> bool:
        try:
            return self._hasher.verify(hashed_password, password)
        except VerifyMismatchError:
            return False

    def create_access_token(self, user_id: uuid.UUID, session_id: uuid.UUID) -> str:
        return self._create_token(
            token_type=TokenType.ACCESS,
            expires_delta=timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES),
            claims={"sub": str(user_id), "sid": str(session_id)},
        )

    def create_refresh_token(self, session_id: uuid.UUID) -> str:
        return self._create_token(
            token_type=TokenType.REFRESH,
            expires_delta=timedelta(days=settings.REFRESH_TOKEN_EXPIRE_DAYS),
            claims={"sid": str(session_id)},
        )

    def decode_token(self, token: str, expected_type: TokenType) -> dict[str, Any]:
        try:
            payload = jwt.decode(
                token, settings.JWT_SECRET_KEY, algorithms=[settings.JWT_ALGORITHM]
            )
        except jwt.InvalidTokenError as exc:
            raise InvalidTokenError(str(exc)) from exc

        if payload.get("type") != expected_type:
            raise InvalidTokenError("Unexpected token type")

        return payload

    def _create_token(
        self, token_type: TokenType, expires_delta: timedelta, claims: dict[str, Any]
    ) -> str:
        now = datetime.now(UTC)
        payload = {
            **claims,
            "type": token_type,
            "iat": now,
            "exp": now + expires_delta,
        }
        return jwt.encode(
            payload, settings.JWT_SECRET_KEY, algorithm=settings.JWT_ALGORITHM
        )


auth_handler = AuthHandler()
