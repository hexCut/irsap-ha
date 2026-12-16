"""Cognito login and shared access-token cache for the IRSAP integration."""

import asyncio
import logging
import time

from botocore import UNSIGNED
from botocore.config import Config
from botocore.exceptions import ClientError
from homeassistant.exceptions import HomeAssistantError
from pycognito import Cognito
import requests

from .const import (
    CLIENT_ID,
    COGNITO_CONNECT_TIMEOUT,
    COGNITO_READ_TIMEOUT,
    DOMAIN,
    LOGIN_TIMEOUT,
    REGION,
    TOKEN_MAX_AGE,
    USER_POOL_ID,
)

_LOGGER = logging.getLogger(__name__)

# boto3 waits up to 60 s per call by default and retries; bound it instead.
# InitiateAuth and RespondToAuthChallenge don't take AWS credentials, so send
# them unsigned: otherwise boto3 looks for credentials when the client is
# created and, finding none, asks the EC2 metadata endpoint (169.254.169.254),
# which outside AWS costs about 2 s of timeouts.
COGNITO_CLIENT_CONFIG = Config(
    signature_version=UNSIGNED,
    connect_timeout=COGNITO_CONNECT_TIMEOUT,
    read_timeout=COGNITO_READ_TIMEOUT,
    retries={"max_attempts": 2},
)

# Public keys pycognito uses to verify the tokens. Unless `pool_jwk` is already
# set, pycognito downloads them at every login (a new Cognito object each
# time), so fetch them here with our timeouts and cache them: they only change
# when AWS rotates them.
JWKS_URL = (
    f"https://cognito-idp.{REGION}.amazonaws.com/{USER_POOL_ID}/.well-known/jwks.json"
)
_jwks_cache = None


def _get_jwks():
    global _jwks_cache
    if _jwks_cache is None:
        response = requests.get(
            JWKS_URL, timeout=(COGNITO_CONNECT_TIMEOUT, COGNITO_READ_TIMEOUT)
        )
        response.raise_for_status()
        _jwks_cache = response.json()
    return _jwks_cache


# Cognito error codes that mean "these credentials are not valid" (as opposed
# to network problems, timeouts or throttling, which are retried)
AUTH_ERROR_CODES = {
    "NotAuthorizedException",
    "UserNotFoundException",
    "PasswordResetRequiredException",
    "UserNotConfirmedException",
}


class IrsapAuthError(HomeAssistantError):
    """The IRSAP cloud rejected the username or password."""


# Keys this module keeps in hass.data[DOMAIN]; async_unload_entry removes them.
AUTH_DATA_KEYS = ("username", "password", "token", "token_obtained_at", "token_lock")


def login_with_srp(username, password):
    "Log in and obtain the access token with Cognito SRP (blocking)."
    try:
        # The only boto3 client of the login, unsigned and with our timeouts
        u = Cognito(
            USER_POOL_ID,
            CLIENT_ID,
            username=username,
            user_pool_region=REGION,
            botocore_config=COGNITO_CLIENT_CONFIG,
        )
        u.pool_jwk = _get_jwks()
        u.authenticate(password=password)
        _LOGGER.debug("Cognito SRP login succeeded")
        return u.access_token
    except ClientError as e:
        code = e.response.get("Error", {}).get("Code")
        if code in AUTH_ERROR_CODES:
            _LOGGER.warning(f"IRSAP rejected the credentials ({code})")
            raise IrsapAuthError("IRSAP rejected the username or password") from e
        _LOGGER.error(f"Error during login: {e}")
        return None
    except Exception as e:
        _LOGGER.error(f"Error during login: {e}")
        # Le chiavi potrebbero essere cambiate (rotazione AWS): al prossimo
        # login vengono riscaricate
        global _jwks_cache
        _jwks_cache = None
        return None


def store_credentials(hass, username, password):
    """Remember the credentials used to obtain new tokens."""
    data = hass.data.setdefault(DOMAIN, {})
    data["username"] = username
    data["password"] = password


async def async_get_token(hass, failed_token=None):
    """Return a valid access token, logging in again only when needed.

    The token is cached in ``hass.data[DOMAIN]`` and reused until it is older
    than ``TOKEN_MAX_AGE``. Pass ``failed_token`` when an API call made with
    that token failed: a new login happens only if the cached token is still
    that one, so when several callers fail at the same time just one of them
    logs in and the others get the new token. A lock makes sure only one SRP
    login runs at a time.
    """
    data = hass.data.setdefault(DOMAIN, {})
    lock = data.setdefault("token_lock", asyncio.Lock())

    async with lock:
        token = data.get("token")
        age = time.monotonic() - data.get("token_obtained_at", 0)
        if token and age < TOKEN_MAX_AGE and (
            failed_token is None or token != failed_token
        ):
            return token

        username = data.get("username")
        password = data.get("password")
        if not username or not password:
            _LOGGER.error("IRSAP credentials not found in hass.data")
            return None

        _LOGGER.debug(
            "Obtaining a new IRSAP access token (%s)",
            "previous token rejected" if failed_token else "no valid cached token",
        )
        try:
            token = await asyncio.wait_for(
                hass.async_add_executor_job(login_with_srp, username, password),
                LOGIN_TIMEOUT,
            )
        except TimeoutError:
            _LOGGER.warning("IRSAP login timed out after %s seconds", LOGIN_TIMEOUT)
            return None
        except IrsapAuthError:
            # Il token in cache non serve più: le credenziali vanno aggiornate
            data.pop("token", None)
            data.pop("token_obtained_at", None)
            raise
        if token:
            data["token"] = token
            data["token_obtained_at"] = time.monotonic()
        return token
