"""Token cache and lock."""

import asyncio
import json
import time
from unittest.mock import MagicMock, patch

import boto3
from botocore import UNSIGNED
import botocore.session
from cryptography.hazmat.primitives.asymmetric import rsa
import jwt
from jwt.algorithms import RSAAlgorithm
import pycognito

from custom_components.irsap_ha import auth
from custom_components.irsap_ha.auth import async_get_token, store_credentials
from custom_components.irsap_ha.const import (
    CLIENT_ID,
    DOMAIN,
    REGION,
    TOKEN_MAX_AGE,
    USER_POOL_ID,
)


async def test_token_is_reused(hass, mock_login):
    store_credentials(hass, "u", "p")
    assert await async_get_token(hass) == "token-1"
    assert await async_get_token(hass) == "token-1"
    assert mock_login.call_count == 1


async def test_token_expires(hass, mock_login):
    store_credentials(hass, "u", "p")
    with patch.object(auth.time, "monotonic", return_value=1000.0):
        assert await async_get_token(hass) == "token-1"
    with patch.object(auth.time, "monotonic", return_value=1000.0 + TOKEN_MAX_AGE + 1):
        assert await async_get_token(hass) == "token-2"
    assert mock_login.call_count == 2


async def test_concurrent_first_login_runs_once(hass):
    """N entities asking for a token at the same time trigger one SRP login."""
    store_credentials(hass, "u", "p")
    calls = []

    def slow_login(username, password):
        calls.append(1)
        import time

        time.sleep(0.05)
        return "token-1"

    with patch.object(auth, "login_with_srp", side_effect=slow_login):
        tokens = await asyncio.gather(*(async_get_token(hass) for _ in range(5)))
    assert tokens == ["token-1"] * 5
    assert len(calls) == 1


async def test_concurrent_forced_refresh_runs_once(hass, mock_login):
    """Several callers reporting the same rejected token cause one new login."""
    store_credentials(hass, "u", "p")
    old = await async_get_token(hass)
    tokens = await asyncio.gather(
        *(async_get_token(hass, failed_token=old) for _ in range(5))
    )
    assert tokens == ["token-2"] * 5
    assert mock_login.call_count == 2


async def test_failed_token_already_replaced(hass, mock_login):
    """A caller holding an old rejected token gets the current one, no login."""
    store_credentials(hass, "u", "p")
    await async_get_token(hass)
    await async_get_token(hass, failed_token="token-1")  # -> token-2
    assert await async_get_token(hass, failed_token="token-1") == "token-2"
    assert mock_login.call_count == 2


async def test_missing_credentials(hass, mock_login):
    hass.data.pop(DOMAIN, None)
    assert await async_get_token(hass) is None
    assert mock_login.call_count == 0


async def test_login_timeout_returns_none_and_releases_lock(hass):
    """A hanging Cognito call can't stall the caller (or the next one)."""
    store_credentials(hass, "u", "p")
    calls = []

    def hanging_login(username, password):
        calls.append(1)
        if len(calls) == 1:
            import time

            time.sleep(0.5)
            return "late-token"
        return "token-2"

    with (
        patch.object(auth, "LOGIN_TIMEOUT", 0.1),
        # a plain function, not a Mock, so it really runs in the executor
        patch.object(auth, "login_with_srp", new=hanging_login),
    ):
        assert await async_get_token(hass) is None
        # the lock was released: the next caller can log in
        assert await async_get_token(hass) == "token-2"
    assert len(calls) == 2


def test_login_uses_cognito_client_with_timeouts():
    with patch.object(auth, "Cognito") as cognito:
        cognito.return_value.access_token = "tok"
        assert auth.login_with_srp("u", "p") == "tok"

    _, kwargs = cognito.call_args
    config = kwargs["botocore_config"]
    assert config is auth.COGNITO_CLIENT_CONFIG
    assert config.connect_timeout == auth.COGNITO_CONNECT_TIMEOUT
    assert config.read_timeout == auth.COGNITO_READ_TIMEOUT
    # unsigned: no lookup of AWS credentials (EC2 metadata) before the login
    assert config.signature_version is UNSIGNED
    assert kwargs["user_pool_region"] == auth.REGION
    cognito.return_value.authenticate.assert_called_once_with(password="p")


def test_cognito_client_does_not_look_up_aws_credentials():
    """The login creates one boto3 client, and it doesn't look for AWS credentials.

    Outside AWS the lookup ends at the EC2 metadata endpoint and costs about
    2 s of timeouts at every login. Cognito is pycognito's real class, which
    builds the real boto3 client; only the SRP exchange is mocked.
    """
    with (
        patch.object(
            botocore.session.Session, "get_credentials", autospec=True
        ) as get_credentials,
        patch.object(boto3, "client", wraps=boto3.client) as client,
        patch.object(pycognito.Cognito, "authenticate"),
    ):
        assert auth.login_with_srp("u", "p") is None  # no tokens set: None

    get_credentials.assert_not_called()
    client.assert_called_once()
    assert client.call_args.args == ("cognito-idp",)
    assert client.call_args.kwargs["region_name"] == auth.REGION
    assert client.call_args.kwargs["config"] is auth.COGNITO_CLIENT_CONFIG


# Real tokens, signed with a test key, so pycognito's own verification runs.
_SIGNING_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
_KID = "test-kid"
_ISSUER = f"https://cognito-idp.{REGION}.amazonaws.com/{USER_POOL_ID}"


def _jwks(private_key=_SIGNING_KEY):
    jwk = json.loads(RSAAlgorithm.to_jwk(private_key.public_key()))
    return {"keys": [{**jwk, "kid": _KID, "alg": "RS256", "use": "sig"}]}


def _cognito_tokens(private_key=_SIGNING_KEY):
    now = int(time.time())
    claims = {"iss": _ISSUER, "iat": now, "exp": now + 3600}
    headers = {"kid": _KID}
    access = jwt.encode(
        {**claims, "token_use": "access", "client_id": CLIENT_ID},
        private_key,
        algorithm="RS256",
        headers=headers,
    )
    id_token = jwt.encode(
        {**claims, "token_use": "id", "aud": CLIENT_ID},
        private_key,
        algorithm="RS256",
        headers=headers,
    )
    return {
        "AuthenticationResult": {
            "AccessToken": access,
            "IdToken": id_token,
            "RefreshToken": "refresh",
            "TokenType": "Bearer",
        }
    }


def _srp_returning(tokens):
    """Patch pycognito's SRP exchange (the only part that calls Cognito)."""
    srp = patch("pycognito.AWSSRP")
    mock = srp.start()
    mock.return_value.authenticate_user.return_value = tokens
    return srp


def test_login_verifies_tokens_with_preset_jwks_without_downloading():
    """pycognito verifies the tokens with the keys we set in ``pool_jwk``.

    Two logins with the real Cognito class: the keys are downloaded once, by
    us, with our timeouts; pycognito never downloads them itself.
    """
    tokens = _cognito_tokens()
    access_token = tokens["AuthenticationResult"]["AccessToken"]
    srp = _srp_returning(tokens)
    try:
        with patch.object(
            auth.requests, "get", return_value=_jwks_response_raw(_jwks())
        ) as get:
            assert auth.login_with_srp("u", "p") == access_token
            assert auth.login_with_srp("u", "p") == access_token
    finally:
        srp.stop()

    # requests.get is shared with pycognito: one call, and it's ours
    get.assert_called_once()
    assert get.call_args.args == (auth.JWKS_URL,)
    assert get.call_args.kwargs["timeout"] == (
        auth.COGNITO_CONNECT_TIMEOUT,
        auth.COGNITO_READ_TIMEOUT,
    )


def test_login_rejects_tokens_signed_with_another_key():
    """The verification is real: a token the cached keys don't match fails."""
    other_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    srp = _srp_returning(_cognito_tokens(other_key))
    try:
        with patch.object(
            auth.requests, "get", return_value=_jwks_response_raw(_jwks())
        ):
            assert auth.login_with_srp("u", "p") is None
    finally:
        srp.stop()
    # dropped, so the next login fetches the keys again
    assert auth._jwks_cache is None


def _jwks_response_raw(body):
    response = MagicMock()
    response.json.return_value = body
    return response


def _jwks_response(keys):
    return _jwks_response_raw({"keys": keys})


def test_login_fetches_jwks_with_timeout_and_caches_it():
    with (
        patch.object(auth, "Cognito") as cognito,
        patch.object(auth.requests, "get", return_value=_jwks_response(["k1"])) as get,
    ):
        cognito.return_value.access_token = "tok"
        assert auth.login_with_srp("u", "p") == "tok"
        assert auth.login_with_srp("u", "p") == "tok"

    get.assert_called_once()  # cached for the second login
    assert get.call_args.args == (auth.JWKS_URL,)
    assert get.call_args.kwargs["timeout"] == (
        auth.COGNITO_CONNECT_TIMEOUT,
        auth.COGNITO_READ_TIMEOUT,
    )
    # pycognito uses the pre-fetched keys instead of its own requests.get
    assert cognito.return_value.pool_jwk == {"keys": ["k1"]}


def test_failed_login_refetches_jwks():
    """After a failure (e.g. AWS rotated the keys) the next login refetches them."""
    with (
        patch.object(auth, "Cognito") as cognito,
        patch.object(auth.requests, "get", return_value=_jwks_response(["k"])) as get,
    ):
        cognito.return_value.authenticate.side_effect = IndexError("unknown kid")
        assert auth.login_with_srp("u", "p") is None
        cognito.return_value.authenticate.side_effect = None
        cognito.return_value.access_token = "tok"
        assert auth.login_with_srp("u", "p") == "tok"
    assert get.call_count == 2


def test_jwks_timeout_fails_login_cleanly():
    with (
        patch.object(auth, "Cognito"),
        patch.object(
            auth.requests, "get", side_effect=auth.requests.Timeout("jwks timed out")
        ),
    ):
        assert auth.login_with_srp("u", "p") is None
    assert auth._jwks_cache is None
