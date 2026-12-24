"""Asks the kagi service beside praison whether a request comes from a passkey sign-in."""

import logging
import os
from urllib.parse import urlsplit

import requests

logger = logging.getLogger(__name__)

COOKIE = "__Host-praison_session"
_TIMEOUT_SECONDS = 3


def service_url() -> str | None:
    """The kagi service; unset or empty turns passkeys off."""
    value = os.environ.get("PRAISON_PASSKEY_SERVICE", "").strip().rstrip("/")
    if not value:
        return None
    if urlsplit(value).scheme not in ("http", "https") or not urlsplit(value).hostname:
        raise ValueError(f"PRAISON_PASSKEY_SERVICE is not an http(s) URL: {value}")
    return value


def signed_in(service: str, token: str | None) -> bool:
    """Whether the service knows this session. Anything but a plain yes is a no."""
    if not token:
        return False
    try:
        response = requests.get(
            f"{service}/auth/passkey",
            headers={"Cookie": f"{COOKIE}={token}"},
            timeout=_TIMEOUT_SECONDS,
            allow_redirects=False,
        )
        return response.status_code == 200 and response.json().get("signedIn") is True
    except (requests.RequestException, ValueError, AttributeError) as exc:
        logger.warning("the passkey service did not answer: %s", type(exc).__name__)
        return False
