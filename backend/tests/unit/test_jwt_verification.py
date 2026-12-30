"""Exercise real local signatures and the FastAPI boundary without contacting Supabase."""

import logging
import ssl
import time
from unittest.mock import Mock
from uuid import uuid4

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import ec, ed25519
from fastapi.testclient import TestClient

from app.api.jwt_auth import InvalidAccessToken, SupabaseJWTVerifier
from app.config import Settings, _env_path
from app.main import create_app
from app.supabase_http import supabase_tls

PROJECT = "https://atlas-test.supabase.co"
ISSUER = f"{PROJECT}/auth/v1"
KID = "3c18c41e-eaf6-43a7-8d3b-c12e8fbf524e"


@pytest.fixture
def settings():
    return Settings(
        _env_file=None,
        app_env="development",
        supabase_url=PROJECT + "/",
        repository="memory",
        supabase_jwt_mode="jwks",
        supabase_jwt_aud="authenticated",
        supabase_jwt_leeway_seconds=30,
        llm_mode="fake",
    )


@pytest.fixture
def signing_pair():
    private = ec.generate_private_key(ec.SECP256R1())
    jwk = jwt.algorithms.ECAlgorithm.to_jwk(private.public_key(), as_dict=True)
    jwk.update(kid=KID, use="sig", alg="ES256", key_ops=["verify"])
    return private, jwk


@pytest.fixture
def claims():
    now = int(time.time())
    return {
        "iss": ISSUER,
        "aud": "authenticated",
        "role": "authenticated",
        "sub": str(uuid4()),
        "session_id": str(uuid4()),
        "iat": now,
        "exp": now + 3600,
        "email": "sensitive@example.invalid",
        "user_metadata": {"name": "private-name"},
    }


def _sign(private, claims, *, kid=KID):
    return jwt.encode(claims, private, algorithm="ES256", headers={"kid": kid})


def test_es256_from_bearer_through_jwks_to_scoped_rest(
    settings, signing_pair, claims, monkeypatch, caplog
):
    private, jwk = signing_pair
    token = _sign(private, claims)
    settings.repository = "supabase"
    settings.supabase_anon_key = uuid4().hex
    caplog.set_level(logging.INFO, logger="uvicorn.error.jwt_auth")
    lookup = Mock(return_value=httpx.Response(
        200,
        json={"keys": [{**jwk, "kid": "other"}, jwk]},
        request=httpx.Request("GET", PROJECT),
    ))
    seen = []

    def rest(method, url, **kwargs):
        headers = kwargs["headers"]
        seen.append(
            method == "GET"
            and url == f"{PROJECT}/rest/v1/trips"
            and kwargs["params"]["user_id"] == f"eq.{claims['sub']}"
            and headers["Authorization"] == f"Bearer {token}"
            and headers["apikey"] == settings.supabase_anon_key
            and kwargs["verify"] is supabase_tls()
        )
        return httpx.Response(200, json=[])

    monkeypatch.setattr(httpx, "get", lookup)
    monkeypatch.setattr(httpx, "request", rest)
    with TestClient(create_app(settings)) as client:
        for _ in range(2):
            response = client.get("/api/trips", headers={"Authorization": f"bEaReR   {token}"})
            assert response.status_code == 200
    assert seen == [True, True]
    lookup.assert_called_once_with(
        f"{ISSUER}/.well-known/jwks.json", timeout=5.0, verify=supabase_tls()
    )
    assert caplog.text.count("JWKS loaded: 2 keys, algs ['ES256']") == 1
    assert all(value not in caplog.text for value in (token, settings.supabase_anon_key, jwk["x"]))


def test_guest_cannot_read_stream_list_or_delete_another_users_trip(
    settings, signing_pair, claims, monkeypatch,
):
    from test_supabase_repository import FakeRestLayer, _record

    from app.repositories.trips import SupabaseTripRepository

    private, jwk = signing_pair
    guest_token = _sign(private, claims | {"is_anonymous": True})
    settings.repository = "supabase"
    settings.supabase_anon_key = "mock-publishable"
    record = _record()
    rest = FakeRestLayer()
    rest.token_owner[guest_token] = claims["sub"]
    monkeypatch.setattr(httpx, "request", rest.request)
    monkeypatch.setattr(httpx, "get", Mock(return_value=httpx.Response(
        200, json={"keys": [jwk]}, request=httpx.Request("GET", PROJECT),
    )))
    owner = SupabaseTripRepository(PROJECT, settings.supabase_anon_key, "jwt-a")
    owner.create(record)
    headers = {"Authorization": f"Bearer {guest_token}"}
    path = f"/api/trips/{record.trip_id}"
    with TestClient(create_app(settings)) as client:
        assert client.get("/api/trips", headers=headers).json()["items"] == []
        assert client.get(path, headers=headers).status_code == 404
        assert client.get(f"{path}/stream", headers=headers).status_code == 404
        assert client.delete(path, headers=headers).status_code == 404
    assert owner.get(record.trip_id) is not None


def test_windows_tls_uses_verified_system_roots_and_honors_ca_overrides(monkeypatch):
    monkeypatch.setattr("app.supabase_http.sys.platform", "win32")
    monkeypatch.delenv("SSL_CERT_FILE", raising=False)
    monkeypatch.delenv("SSL_CERT_DIR", raising=False)
    # Bypass the process cache so no mocked trust policy survives this test.
    context = supabase_tls.__wrapped__()
    assert isinstance(context, ssl.SSLContext)
    assert context.verify_mode == ssl.CERT_REQUIRED
    assert context.check_hostname
    monkeypatch.setenv("SSL_CERT_FILE", "operator-ca.pem")
    assert supabase_tls.__wrapped__() is True


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        ("expired", "expired"),
        ("future_iat", "not_yet_valid"),
        ("future_nbf", "not_yet_valid"),
        ("wrong_signer", "bad_signature"),
        ("unknown", "unknown_kid"),
        ("unreachable", "jwks_fetch_failed"),
        ("wrong_iss", "invalid_issuer"),
        ("wrong_aud", "invalid_audience"),
        ("missing_iss", "invalid_issuer"),
        ("missing_aud", "invalid_audience"),
        ("missing_sub", "missing_sub"),
        ("blank_sub", "missing_sub"),
        ("unsupported", "unsupported_algorithm"),
        ("missing_exp", "malformed_token"),
        ("invalid_exp", "malformed_token"),
        ("missing_kid", "malformed_token"),
        ("malformed", "malformed_token"),
    ],
)
def test_rejections_are_classified_and_sanitized(
    settings, signing_pair, claims, change, reason, caplog
):
    private, jwk = signing_pair
    fetch = Mock(return_value={"keys": [jwk]})
    now = int(time.time())
    kid = KID
    if change == "expired":
        claims["exp"] = now - 120
    elif change.startswith("future_"):
        claims[change.removeprefix("future_")] = now + 120
    elif change == "wrong_signer":
        private = ec.generate_private_key(ec.SECP256R1())
    elif change == "unknown":
        kid = "unknown"
    elif change == "unreachable":
        fetch.side_effect = httpx.ConnectError("private-transport-context")
    elif change == "wrong_iss":
        claims["iss"] = "https://other.supabase.co/auth/v1"
    elif change == "wrong_aud":
        claims["aud"] = "anon"
    elif change == "missing_kid":
        kid = ""
    elif change.startswith("missing_"):
        claims.pop(change.removeprefix("missing_"))
    elif change == "blank_sub":
        claims["sub"] = " "
    elif change == "invalid_exp":
        claims["exp"] = "invalid"
    token = _sign(private, claims, kid=kid)
    if change == "unsupported":
        token = jwt.encode(claims, uuid4().hex, algorithm="HS256", headers={"kid": kid})
    elif change == "malformed":
        token = "invalid-format"
    app = create_app(settings)
    app.state.jwt_verifier = SupabaseJWTVerifier(settings, fetch_jwks=fetch)
    with TestClient(app) as client:
        response = client.get("/api/trips", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 401
    assert response.headers["WWW-Authenticate"] == "Bearer"
    assert response.json()["error"] == {
        "code": "unauthorized",
        "message": "A valid bearer token is required.",
        "details": [{"reason": reason}],
    }
    assert f"JWT rejected reason={reason} " in caplog.text
    if change == "expired":
        for field in (
            f"alg=ES256 kid={KID}", f"iss={ISSUER} aud=authenticated",
            f"expected_iss={ISSUER} expected_aud=authenticated", f"exp={claims['exp']} now=",
        ):
            assert field in caplog.text
    if change == "unknown":
        assert fetch.call_count == 2
    if change == "unreachable":
        assert fetch.call_count == 1
        assert "JWKS fetch failed" in caplog.text
    if change in {"unsupported", "malformed", "missing_kid"}:
        fetch.assert_not_called()
    private_values = (token, jwk["x"], claims["email"], claims["session_id"], "private-name",
                      "private-transport-context", "Authorization:")
    assert all(value not in caplog.text for value in private_values)


def test_small_clock_skew_and_audience_list(settings, signing_pair, claims):
    private, jwk = signing_pair
    verifier = SupabaseJWTVerifier(settings, fetch_jwks=lambda: {"keys": [jwk]})
    now = int(time.time())
    for change in ({"iat": now + 10, "nbf": now + 10}, {"exp": now - 10}):
        token = _sign(private, {**claims, **change, "aud": ["authenticated"]})
        assert verifier.verify(token)["sub"] == claims["sub"]
    settings.supabase_jwt_leeway_seconds = 0
    with pytest.raises(InvalidAccessToken, match="expired"):
        verifier.verify(token)


def test_eddsa_and_key_selection_by_kid(settings, signing_pair, claims):
    _, ec_jwk = signing_pair
    private = ed25519.Ed25519PrivateKey.generate()
    jwk = jwt.algorithms.OKPAlgorithm.to_jwk(private.public_key(), as_dict=True)
    jwk.update(kid="another-id", use="sig", alg="EdDSA")
    verifier = SupabaseJWTVerifier(settings, fetch_jwks=lambda: {"keys": [ec_jwk, jwk]})
    token = jwt.encode(claims, private, algorithm="EdDSA", headers={"kid": "another-id"})
    assert verifier.verify(token)["sub"] == claims["sub"]
    wrong = jwt.encode(claims, private, algorithm="EdDSA", headers={"kid": KID})
    with pytest.raises(InvalidAccessToken, match="unsupported_algorithm"):
        verifier.verify(wrong)


def test_untrusted_metadata_and_transport_errors_cannot_leak(settings, signing_pair, claims, caplog):
    private, _ = signing_pair
    fetch = Mock(side_effect=httpx.ConnectError("private-transport-context"))
    verifier = SupabaseJWTVerifier(settings, fetch_jwks=fetch)
    claims.update(iss=ISSUER + "?token=private-query", aud=["sb_publishable_private", "x\nprivate"])
    token = _sign(private, claims, kid="x\nprivate-header")
    with pytest.raises(InvalidAccessToken, match="jwks_fetch_failed"):
        verifier.verify(token)
    assert "private" not in caplog.text
    assert "sb_publishable" not in caplog.text


@pytest.mark.parametrize("env", ["production", "test", None])
def test_401_is_generic_outside_explicit_development(monkeypatch, env):
    monkeypatch.delenv("APP_ENV", raising=False)
    monkeypatch.delenv("ENV", raising=False)
    if env:
        monkeypatch.setenv("ENV", env)
    settings = Settings(_env_file=None, repository="memory")
    with TestClient(create_app(settings)) as client:
        response = client.get("/api/trips", headers={"Authorization": "Basic invalid"})
    assert response.status_code == 401
    assert response.json()["error"]["details"] == []
    assert "malformed_token" not in response.text


@pytest.mark.parametrize("name", ["ENV", "APP_ENV"])
def test_development_env_enables_diagnostics(monkeypatch, name):
    monkeypatch.delenv("ENV", raising=False)
    monkeypatch.delenv("APP_ENV", raising=False)
    monkeypatch.setenv(name, "development")
    assert Settings(_env_file=None).show_auth_diagnostics


def test_dotenv_lookup_uses_explicit_project_paths_and_prefers_process_env(tmp_path, monkeypatch):
    backend = tmp_path / "backend"
    backend.mkdir()
    monkeypatch.delenv("SUPABASE_URL", raising=False)
    (tmp_path / ".env").write_text(f"SUPABASE_URL={PROJECT}\n", encoding="utf-8")
    assert Settings(_env_file=_env_path(backend)).supabase_url == PROJECT
    (backend / ".env").write_text("SUPABASE_URL=https://second.example\n", encoding="utf-8")
    assert Settings(_env_file=_env_path(backend)).supabase_url == "https://second.example"
    monkeypatch.setenv("SUPABASE_URL", "https://explicit.example")
    assert Settings(_env_file=_env_path(backend)).supabase_url == "https://explicit.example"


def test_tls_error_is_diagnosed_and_not_cached(settings, signing_pair, claims, caplog):
    private, jwk = signing_pair
    failure = httpx.ConnectError("private context")
    failure.__cause__ = ssl.SSLCertVerificationError()
    fetch = Mock(side_effect=[failure, {"keys": [jwk]}])
    verifier = SupabaseJWTVerifier(settings, fetch_jwks=fetch)
    token = _sign(private, claims)
    with pytest.raises(InvalidAccessToken, match="jwks_fetch_failed"):
        verifier.verify(token)
    assert "certificate_verification_failed" in caplog.text
    assert "private context" not in caplog.text
    assert verifier.verify(token)["sub"] == claims["sub"]
    assert fetch.call_count == 2
