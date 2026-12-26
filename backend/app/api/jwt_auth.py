"""Local verification of Supabase access tokens."""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from typing import Any

import httpx
import jwt
from jwt import PyJWK

from app.config import Settings


class InvalidAccessToken(ValueError):
    """Raised when a bearer token is missing required trusted claims or signature."""


class SupabaseJWTVerifier:
    """Verify HS256 or asymmetric Supabase JWTs with a cached JWKS set."""

    def __init__(
        self,
        settings: Settings,
        *,
        fetch_jwks: Callable[[], dict[str, Any]] | None = None,
        cache_seconds: int = 600,
    ) -> None:
        self._settings = settings
        self._fetcher = fetch_jwks or self._http_fetch_jwks
        self._cache_seconds = cache_seconds
        self._jwks: dict[str, Any] | None = None
        self._cached_at = 0.0
        self._lock = threading.Lock()

    @property
    def issuer(self) -> str:
        return f"{self._settings.supabase_url.rstrip('/')}/auth/v1"

    @property
    def jwks_url(self) -> str:
        return f"{self.issuer}/.well-known/jwks.json"

    def verify(self, token: str) -> dict[str, Any]:
        """Return verified claims; never infer allowed algorithms from token input."""
        if not token or len(token) > 16_384:
            raise InvalidAccessToken("Invalid access token.")
        try:
            header = jwt.get_unverified_header(token)
            algorithm = header.get("alg")
            if not isinstance(algorithm, str) or algorithm.lower() == "none":
                raise InvalidAccessToken("Invalid access token.")

            if self._settings.supabase_jwt_mode == "hs256":
                if algorithm != "HS256":
                    raise InvalidAccessToken("Invalid access token.")
                secret = self._settings.supabase_jwt_secret.get_secret_value()
                if not secret:
                    raise InvalidAccessToken("Authentication is not configured.")
                key: Any = secret
                algorithms = ["HS256"]
            else:
                if algorithm not in {"ES256", "RS256", "EdDSA"}:
                    raise InvalidAccessToken("Invalid access token.")
                kid = header.get("kid")
                if not isinstance(kid, str) or not kid:
                    raise InvalidAccessToken("Invalid access token.")
                signing_key = self._get_signing_key(kid)
                if signing_key.algorithm_name != algorithm:
                    raise InvalidAccessToken("Invalid access token.")
                key = signing_key.key
                algorithms = [signing_key.algorithm_name]

            claims = jwt.decode(
                token,
                key=key,
                algorithms=algorithms,
                audience=self._settings.supabase_jwt_aud,
                issuer=self.issuer,
                options={"require": ["exp", "aud", "iss", "sub"]},
            )
            if not isinstance(claims.get("sub"), str) or not claims["sub"]:
                raise InvalidAccessToken("Invalid access token.")
            return claims
        except InvalidAccessToken:
            raise
        except (jwt.PyJWTError, httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
            raise InvalidAccessToken("Invalid access token.") from exc

    def _get_signing_key(self, kid: str) -> PyJWK:
        with self._lock:
            jwks = self._load_jwks(force=False)
            key = self._find_key(jwks, kid)
            if key is None:
                # One and only one refresh on an unknown key id.
                jwks = self._load_jwks(force=True)
                key = self._find_key(jwks, kid)
            if key is None:
                raise InvalidAccessToken("Invalid access token.")
            return key

    def _load_jwks(self, *, force: bool) -> dict[str, Any]:
        now = time.monotonic()
        if not force and self._jwks is not None and now - self._cached_at < self._cache_seconds:
            return self._jwks
        jwks = self._fetcher()
        if not isinstance(jwks, dict) or not isinstance(jwks.get("keys"), list):
            raise InvalidAccessToken("Invalid access token.")
        self._jwks = jwks
        self._cached_at = now
        return jwks

    @staticmethod
    def _find_key(jwks: dict[str, Any], kid: str) -> PyJWK | None:
        for item in jwks["keys"]:
            if isinstance(item, dict) and item.get("kid") == kid and item.get("use", "sig") == "sig":
                try:
                    return PyJWK.from_dict(item)
                except (jwt.PyJWTError, ValueError, TypeError):
                    return None
        return None

    def _http_fetch_jwks(self) -> dict[str, Any]:
        response = httpx.get(self.jwks_url, timeout=5.0)
        response.raise_for_status()
        return response.json()
