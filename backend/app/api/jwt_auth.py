"""Local verification of Supabase access tokens."""

from __future__ import annotations

import logging
import re
import ssl
import threading
import time
from collections.abc import Callable
from typing import Any

import httpx
import jwt
from jwt import PyJWK

from app.config import Settings
from app.supabase_http import supabase_tls

logger = logging.getLogger("uvicorn.error.jwt_auth")
_ASYMMETRIC = frozenset({"ES256", "RS256", "EdDSA"})
_MAX_TOKEN_SIZE = 16_384


class InvalidAccessToken(ValueError):
    """Only a stable reason code may cross the verification boundary."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


def _reason(exc: Exception) -> str:
    match exc:
        case InvalidAccessToken():
            return exc.reason
        case jwt.ExpiredSignatureError():
            return "expired"
        case jwt.ImmatureSignatureError():
            return "not_yet_valid"
        case jwt.InvalidSignatureError():
            return "bad_signature"
        case jwt.InvalidIssuerError():
            return "invalid_issuer"
        case jwt.InvalidAudienceError():
            return "invalid_audience"
        case jwt.MissingRequiredClaimError():
            return {"iss": "invalid_issuer", "aud": "invalid_audience", "sub": "missing_sub"}.get(
                exc.claim, "malformed_token"
            )
        case jwt.InvalidAlgorithmError():
            return "unsupported_algorithm"
        case _:
            return "malformed_token"


def _identifier(value: object) -> str | None:
    """Bound untrusted log fields and exclude credentials and control characters."""
    if isinstance(value, str) and re.fullmatch(r"(?!sb_|eyJ)[a-zA-Z0-9_-]{1,64}", value):
        return value
    return None


def _issuer(value: object) -> str | None:
    if isinstance(value, str) and re.fullmatch(
        r"https?://[a-zA-Z0-9.-]{1,253}(:[0-9]{1,5})?(/auth/v1)?/?", value
    ):
        return value
    return _identifier(value)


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
        self._keys: dict[str, PyJWK] | None = None
        self._cached_at = 0.0
        self._lock = threading.Lock()

    @property
    def issuer(self) -> str:
        return f"{self._settings.supabase_url.rstrip('/')}/auth/v1"

    @property
    def jwks_url(self) -> str:
        return f"{self.issuer}/.well-known/jwks.json"

    def verify(self, token: str) -> dict[str, Any]:
        """Return only signature-verified claims. Never log raw exceptions or JWTs."""
        header: dict[str, Any] = {}
        try:
            if not token or len(token) > _MAX_TOKEN_SIZE:
                raise InvalidAccessToken("malformed_token")
            header = jwt.get_unverified_header(token)
            key, algorithm = self._verification_key(header)
            claims = jwt.decode(
                token,
                key=key,
                algorithms=[algorithm],
                audience=self._settings.supabase_jwt_aud,
                issuer=self.issuer,
                leeway=self._settings.supabase_jwt_leeway_seconds,
                options={"require": ["exp", "aud", "iss", "sub"]},
            )
            if not isinstance(claims["sub"], str) or not claims["sub"].strip():
                raise InvalidAccessToken("missing_sub")
            return claims
        except (jwt.PyJWTError, ValueError, KeyError, TypeError, OverflowError, RecursionError) as exc:
            reason = _reason(exc)
            self._log_rejection(reason, header, token)
            raise InvalidAccessToken(reason) from None

    def _log_rejection(self, reason: str, header: dict[str, Any], token: str) -> None:
        # Decode only after rejection, solely for the diagnostic fields below.
        claims: dict[str, Any] = {}
        if header:
            try:
                claims = jwt.decode(token, options={"verify_signature": False})
            except (jwt.PyJWTError, ValueError, TypeError, RecursionError):
                pass
        aud = claims.get("aud")
        exp = claims.get("exp")
        logger.warning(
            "JWT rejected reason=%s alg=%s kid=%s iss=%s aud=%s expected_iss=%s "
            "expected_aud=%s exp=%s now=%d",
            reason,
            _identifier(header.get("alg")),
            _identifier(header.get("kid")),
            _issuer(claims.get("iss")),
            [_identifier(a) for a in aud[:5]] if isinstance(aud, list) else _identifier(aud),
            _issuer(self.issuer),
            _identifier(self._settings.supabase_jwt_aud),
            exp if isinstance(exp, int) and 0 <= exp < 10**12 else None,
            int(time.time()),
        )

    def _verification_key(self, header: dict[str, Any]) -> tuple[Any, str]:
        algorithm = header.get("alg")
        if not isinstance(algorithm, str) or not algorithm:
            raise InvalidAccessToken("malformed_token")
        if self._settings.supabase_jwt_mode == "hs256":
            secret = self._settings.supabase_jwt_secret.get_secret_value()
            if algorithm != "HS256" or not secret:
                raise InvalidAccessToken("unsupported_algorithm")
            return secret, "HS256"

        if algorithm not in _ASYMMETRIC:
            raise InvalidAccessToken("unsupported_algorithm")
        kid = header.get("kid")
        if not isinstance(kid, str) or not kid.strip():
            raise InvalidAccessToken("malformed_token")
        with self._lock:
            key = self._load_jwks(force=False).get(kid)
            if key is None:
                key = self._load_jwks(force=True).get(kid)
        if key is None:
            raise InvalidAccessToken("unknown_kid")
        if key.algorithm_name != algorithm:
            raise InvalidAccessToken("unsupported_algorithm")
        return key.key, key.algorithm_name

    def _load_jwks(self, *, force: bool) -> dict[str, PyJWK]:
        fresh = time.monotonic() - self._cached_at < self._cache_seconds
        if not force and self._keys is not None and fresh:
            return self._keys
        try:
            document = self._fetcher()
            if not isinstance(document, dict) or not isinstance(document.get("keys"), list):
                raise TypeError
            keys: dict[str, PyJWK] = {}
            for item in document["keys"]:
                if not isinstance(item, dict) or item.get("use", "sig") != "sig":
                    continue
                kid = item.get("kid")
                if not isinstance(kid, str) or not kid or item.get("kty") not in ("EC", "RSA", "OKP"):
                    continue
                if "alg" in item and item["alg"] not in _ASYMMETRIC:
                    continue
                key = PyJWK.from_dict(item)
                if key.algorithm_name in _ASYMMETRIC:
                    keys[kid] = key
        except (
            httpx.HTTPError, jwt.PyJWTError, OSError, TypeError, ValueError, KeyError, RuntimeError,
        ) as exc:
            # HTTP errors and invalid JWK exceptions may include URLs or key material.
            cause = exc
            for _ in range(5):
                nested = cause.__cause__ or cause.__context__
                if isinstance(cause, ssl.SSLCertVerificationError) or nested is None:
                    break
                cause = nested
            logger.error(
                "JWKS fetch failed reason=jwks_fetch_failed cause=%s status=%s",
                "certificate_verification_failed"
                if isinstance(cause, ssl.SSLCertVerificationError)
                else type(exc).__name__,
                exc.response.status_code if isinstance(exc, httpx.HTTPStatusError) else None,
            )
            raise InvalidAccessToken("jwks_fetch_failed") from None

        self._keys = keys
        self._cached_at = time.monotonic()
        algorithms = sorted({k.algorithm_name for k in keys.values()})
        logger.info("JWKS loaded: %d keys, algs %s", len(keys), algorithms)
        return keys

    def _http_fetch_jwks(self) -> dict[str, Any]:
        if not self._settings.supabase_url:
            logger.error("JWKS fetch failed because SUPABASE_URL is missing")
            raise ValueError
        response = httpx.get(self.jwks_url, timeout=5.0, verify=supabase_tls())
        response.raise_for_status()
        return response.json()
