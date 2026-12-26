"""Request-scoped Supabase authentication dependency."""

import asyncio
from typing import Annotated, Any

from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, ConfigDict

from app.api.jwt_auth import InvalidAccessToken, SupabaseJWTVerifier

bearer = HTTPBearer(auto_error=False, scheme_name="SupabaseBearer")


class CurrentUser(BaseModel):
    model_config = ConfigDict(arbitrary_types_allowed=True)

    user_id: str
    access_token: str
    expires_at: int


async def get_current_user(
    request: Request,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
) -> CurrentUser:
    """Verify the caller's token and retain it only for its request/run scope."""
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise HTTPException(
            status_code=401,
            detail={"code": "unauthorized", "message": "A valid bearer token is required."},
            headers={"WWW-Authenticate": "Bearer"},
        )
    verifier: SupabaseJWTVerifier = request.app.state.jwt_verifier
    try:
        claims: dict[str, Any] = await asyncio.to_thread(verifier.verify, credentials.credentials)
    except InvalidAccessToken:
        raise HTTPException(
            status_code=401,
            detail={"code": "unauthorized", "message": "A valid bearer token is required."},
            headers={"WWW-Authenticate": "Bearer"},
        ) from None
    return CurrentUser(
        user_id=claims["sub"],
        access_token=credentials.credentials,
        expires_at=int(claims["exp"]),
    )
