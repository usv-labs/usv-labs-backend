import uuid

from fastapi import APIRouter, Request, Response, status

from app.core.rate_limit import limiter

from .dependencies import CurrentUserDep
from .schemas import (
    AccessTokenResponse,
    LoginRequest,
    LogoutRequest,
    RefreshRequest,
    RegisterRequest,
    SessionResponse,
    TokenResponse,
    UserResponse,
)
from .service import AuthServiceDep

auth_router = APIRouter(prefix="/auth", tags=["Authentication"])


@auth_router.post(
    "/register", status_code=status.HTTP_201_CREATED, response_model=UserResponse
)
@limiter.limit("20/minute")
async def register(
    payload: RegisterRequest,
    request: Request,
    response: Response,
    auth_service: AuthServiceDep,
):
    return await auth_service.register(payload)


@auth_router.post(
    "/login", status_code=status.HTTP_200_OK, response_model=TokenResponse
)
@limiter.limit("20/minute")
async def login(
    payload: LoginRequest,
    request: Request,
    response: Response,
    auth_service: AuthServiceDep,
):
    return await auth_service.login(
        payload,
        user_agent=request.headers.get("user-agent"),
        ip_address=request.client.host if request.client else None,
    )


@auth_router.post(
    "/refresh", status_code=status.HTTP_200_OK, response_model=AccessTokenResponse
)
async def refresh(payload: RefreshRequest, auth_service: AuthServiceDep):
    return await auth_service.refresh_access_token(payload)


@auth_router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(payload: LogoutRequest, auth_service: AuthServiceDep):
    await auth_service.logout(payload)


@auth_router.get(
    "/sessions", status_code=status.HTTP_200_OK, response_model=list[SessionResponse]
)
async def list_sessions(current_user: CurrentUserDep, auth_service: AuthServiceDep):
    return await auth_service.list_sessions(
        current_user.user.id, current_user.session_id
    )


@auth_router.delete("/sessions/{session_id}", status_code=status.HTTP_204_NO_CONTENT)
async def revoke_session(
    session_id: uuid.UUID, current_user: CurrentUserDep, auth_service: AuthServiceDep
):
    await auth_service.revoke_session(current_user.user.id, session_id)


@auth_router.delete("/sessions", status_code=status.HTTP_204_NO_CONTENT)
async def revoke_other_sessions(
    current_user: CurrentUserDep, auth_service: AuthServiceDep
):
    await auth_service.revoke_other_sessions(
        current_user.user.id, current_user.session_id
    )
