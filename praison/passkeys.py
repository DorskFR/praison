"""Asks the kagi service beside praison whether a request comes from a passkey sign-in."""

import logging
import os
from urllib.parse import urlsplit

import requests

logger = logging.getLogger(__name__)

COOKIE = "__Host-praison_session"
_TIMEOUT_SECONDS = 3


def _host(url: str) -> str:
    """Host and port of an http(s) URL, empty for anything else."""
    try:
        parts = urlsplit(url)
        hostname = parts.hostname
    except ValueError:
        return ""
    return parts.netloc if parts.scheme in ("http", "https") and hostname else ""


def service_url() -> str | None:
    """The kagi service; unset or empty turns passkeys off."""
    value = os.environ.get("PRAISON_PASSKEY_SERVICE", "").strip().rstrip("/")
    if not value:
        return None
    if not _host(value):
        logger.error("passkeys off: PRAISON_PASSKEY_SERVICE is not an http(s) URL: %s", value)
        return None
    return value


def same_origin(origin: str | None, site: str | None, host: str | None) -> bool:
    """A browser names the page a POST comes from. Same-site cookies alone let siblings in."""
    return bool(host) and _host(origin or "") == host and site in (None, "same-origin")


def signed_in(service: str, token: str | None) -> bool:
    """Whether the service knows this session. Anything but a plain yes is a no."""
    if not token:
        return False
    try:
        with requests.Session() as http:
            http.trust_env = False  # no proxy may see the session
            response = http.get(
                f"{service}/auth/passkey",
                headers={"Cookie": f"{COOKIE}={token}"},
                timeout=_TIMEOUT_SECONDS,
                allow_redirects=False,
            )
        return response.status_code == 200 and response.json().get("signedIn") is True
    except (requests.RequestException, ValueError, AttributeError) as exc:
        logger.warning("the passkey service did not answer: %s", type(exc).__name__)
        return False
