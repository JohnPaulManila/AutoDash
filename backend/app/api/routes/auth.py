from fastapi import APIRouter, Request

from app.api.deps import DbSession, client_ip
from app.core.errors import AppError
from app.core.rate_limit import login_limiter
from app.schemas.api import LoginRequest, RefreshRequest, RegisterRequest, RegisterResponse, TokenResponse, UserOut
from app.services.accounts import login, register_account, revoke_refresh, rotate_refresh

router = APIRouter(prefix="/auth")


@router.post("/register", response_model=RegisterResponse)
def register(body: RegisterRequest, request: Request, db: DbSession):
    user, organization, access, refresh, expires_in = register_account(
        db,
        email=body.email,
        password=body.password,
        full_name=body.full_name,
        organization_name=body.organization_name,
        ip=client_ip(request),
    )
    return RegisterResponse(
        access_token=access,
        refresh_token=refresh,
        expires_in=expires_in,
        user=UserOut.model_validate(user),
        organization=organization,
    )


@router.post("/login", response_model=TokenResponse)
def login_route(body: LoginRequest, request: Request, db: DbSession):
    if not login_limiter.allow(client_ip(request) or "unknown"):
        raise AppError(429, "Too many login attempts. Wait a minute and try again.")
    _user, access, refresh, expires_in = login(db, email=body.email, password=body.password, ip=client_ip(request))
    return TokenResponse(access_token=access, refresh_token=refresh, expires_in=expires_in)


@router.post("/refresh", response_model=TokenResponse)
def refresh(body: RefreshRequest, db: DbSession):
    _user, access, refresh, expires_in = rotate_refresh(db, body.refresh_token)
    return TokenResponse(access_token=access, refresh_token=refresh, expires_in=expires_in)


@router.post("/logout")
def logout(body: RefreshRequest, db: DbSession):
    revoke_refresh(db, body.refresh_token)
    return {"status": "ok"}
