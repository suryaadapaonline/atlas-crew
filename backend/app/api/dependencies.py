"""Request-scoped Supabase authentication dependency."""

import asyncio
from typing import Annotated, Any

from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, ConfigDict, Field

from app.api.jwt_auth import InvalidAccessToken, SupabaseJWTVerifier

bearer = HTTPBearer(auto_error=False, scheme_name="SupabaseBearer")


class CurrentUser(BaseModel):
    model_config = ConfigDict(arbitrary_types_allowed=True)

    user_id: str
    access_token: str = Field(repr=False)
    expires_at: int
    is_anonymous: bool = False


async def get_current_user(
    request: Request,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
) -> CurrentUser:
    """Verify the caller's token and retain it only for its request/run scope."""
    token = credentials.credentials.strip() if credentials else ""
    verifier: SupabaseJWTVerifier = request.app.state.jwt_verifier
    try:
        claims: dict[str, Any] = await asyncio.to_thread(verifier.verify, token)
    except InvalidAccessToken as exc:
        detail = {"code": "unauthorized", "message": "A valid bearer token is required."}
        if request.app.state.settings.show_auth_diagnostics:
            detail["reason"] = exc.reason
        raise HTTPException(
            status_code=401,
            detail=detail,
            headers={"WWW-Authenticate": "Bearer"},
        ) from None
    return CurrentUser(
        user_id=claims["sub"],
        access_token=token,
        expires_at=int(claims["exp"]),
        is_anonymous=claims.get("is_anonymous") is True,
    )
