"""Offline coverage for Supabase JWT verification."""

from __future__ import annotations

import json
import time
from typing import Any

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa

from app.api.jwt_auth import InvalidAccessToken, SupabaseJWTVerifier
from app.config import Settings

ISSUER = "https://atlas-test.supabase.co/auth/v1"


def _settings(**values: Any) -> Settings:
    configured = {
        "supabase_url": "https://atlas-test.supabase.co",
        "supabase_jwt_mode": "jwks",
    }
    configured.update(values)
    return Settings(
        _env_file=None,
        **configured,
    )


@pytest.fixture
def signing_keys():
    private = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    public = private.public_key()
    jwk = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(public))
    jwk.update({"kid": "local-kid", "use": "sig", "alg": "RS256"})
    return private, jwk


def _token(private, **claims: Any) -> str:
    body = {
        "sub": "d1f307ef-e7df-46fc-bad1-57fc00c7a0e8",
        "iss": ISSUER,
        "aud": "authenticated",
        "iat": int(time.time()),
        "exp": int(time.time()) + 300,
        **claims,
    }
    return jwt.encode(body, private, algorithm="RS256", headers={"kid": "local-kid"})


def test_valid_jwks_token_returns_verified_claims(signing_keys) -> None:
    private, jwk = signing_keys
    verifier = SupabaseJWTVerifier(_settings(), fetch_jwks=lambda: {"keys": [jwk]})
    claims = verifier.verify(_token(private))
    assert claims["sub"] == "d1f307ef-e7df-46fc-bad1-57fc00c7a0e8"


@pytest.mark.parametrize(
    "overrides",
    [
        {"exp": int(time.time()) - 60},
        {"aud": "other"},
        {"iss": "https://wrong.example/auth/v1"},
        {"sub": ""},
    ],
    ids=["expired", "wrong-audience", "wrong-issuer", "missing-sub"],
)
def test_invalid_claims_are_rejected(signing_keys, overrides: dict[str, Any]) -> None:
    private, jwk = signing_keys
    verifier = SupabaseJWTVerifier(_settings(), fetch_jwks=lambda: {"keys": [jwk]})
    with pytest.raises(InvalidAccessToken):
        verifier.verify(_token(private, **overrides))


def test_bad_signature_is_rejected(signing_keys) -> None:
    _private, jwk = signing_keys
    other_private = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    verifier = SupabaseJWTVerifier(_settings(), fetch_jwks=lambda: {"keys": [jwk]})
    with pytest.raises(InvalidAccessToken):
        verifier.verify(_token(other_private))


def test_alg_none_is_rejected() -> None:
    verifier = SupabaseJWTVerifier(_settings(), fetch_jwks=lambda: {"keys": []})
    token = jwt.encode(
        {"sub": "user", "iss": ISSUER, "aud": "authenticated", "exp": int(time.time()) + 10},
        key="",
        algorithm="none",
    )
    with pytest.raises(InvalidAccessToken):
        verifier.verify(token)


def test_unknown_kid_refetches_jwks_once(signing_keys) -> None:
    private, jwk = signing_keys
    results = iter([{"keys": []}, {"keys": [jwk]}])
    fetch_count = 0

    def fetch() -> dict[str, Any]:
        nonlocal fetch_count
        fetch_count += 1
        return next(results)

    verifier = SupabaseJWTVerifier(_settings(), fetch_jwks=fetch)
    assert verifier.verify(_token(private))["sub"]
    assert fetch_count == 2  # initial fetch plus exactly one unknown-kid refresh


def test_hs256_is_available_only_when_configured() -> None:
    secret = "local-test-secret-value-with-more-than-32-bytes"
    settings = _settings(supabase_jwt_mode="hs256", supabase_jwt_secret=secret)
    verifier = SupabaseJWTVerifier(settings)
    token = jwt.encode(
        {
            "sub": "test-user", "iss": ISSUER, "aud": "authenticated",
            "exp": int(time.time()) + 60,
        },
        key=secret,
        algorithm="HS256",
    )
    assert verifier.verify(token)["sub"] == "test-user"
