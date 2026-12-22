"""Replaceable authentication dependency for M6 Supabase JWT verification."""

from pydantic import BaseModel


class CurrentUser(BaseModel):
    user_id: str


async def get_current_user() -> CurrentUser:
    """Return a fixed development identity until Supabase Auth is integrated."""
    return CurrentUser(user_id="dev-user")
