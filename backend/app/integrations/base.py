"""Shared safety rules for calling customers' systems."""
from __future__ import annotations

import ipaddress
import socket
from collections.abc import Callable
from urllib.parse import urlparse

import httpx

from app.core.config import settings

TIMEOUT = httpx.Timeout(20.0, connect=10.0)
MAX_RESPONSE_BYTES = 20 * 1024 * 1024
MAX_RECORDS = 5000


class ConnectorError(Exception):
    """A problem the admin can act on (wrong key, unreachable server). The message is
    shown to them, so it never contains a secret."""


def public_base_url(url: str, resolve: Callable = socket.getaddrinfo) -> str:
    """Normalise a customer-supplied server address and refuse anything that is not a
    public HTTPS server. Without this, an admin could point Axiom at its own private
    network (the database, the AI model, cloud metadata) and read the answers back."""
    parsed = urlparse((url or "").strip())
    if parsed.scheme not in ("https", "http") or not parsed.hostname:
        raise ConnectorError("Enter the full address, for example https://yourcompany.odoo.com")
    dev = settings.environment == "development"
    if parsed.scheme != "https" and not dev:
        raise ConnectorError("The address must start with https://")
    if parsed.username or parsed.password:
        raise ConnectorError("Put credentials in their own fields, not in the address")
    if not dev:
        try:
            addresses = {info[4][0] for info in resolve(parsed.hostname, parsed.port or 443)}
        except OSError as exc:
            raise ConnectorError(f"Could not find the server {parsed.hostname}") from exc
        for address in addresses:
            if not ipaddress.ip_address(address.split("%")[0]).is_global:
                raise ConnectorError("That address points to a private network, which is not allowed")
    port = f":{parsed.port}" if parsed.port else ""
    return f"{parsed.scheme}://{parsed.hostname}{port}"


def new_client() -> httpx.Client:
    # No redirects: a redirect to a private address would undo the check above.
    return httpx.Client(timeout=TIMEOUT, follow_redirects=False)


def json_of(response: httpx.Response, what: str) -> dict:
    if len(response.content) > MAX_RESPONSE_BYTES:
        raise ConnectorError(f"{what} sent a response larger than {MAX_RESPONSE_BYTES // 1024 // 1024} MB")
    if response.status_code in (301, 302, 303, 307, 308):
        raise ConnectorError(f"{what} redirected the request; enter the final address instead")
    if response.status_code in (401, 403):
        raise ConnectorError(f"{what} refused the credentials (HTTP {response.status_code})")
    if response.status_code >= 400:
        raise ConnectorError(f"{what} returned an error (HTTP {response.status_code})")
    try:
        data = response.json()
    except ValueError as exc:
        raise ConnectorError(f"{what} did not answer with data; check the address") from exc
    if not isinstance(data, dict):
        raise ConnectorError(f"{what} sent an unexpected answer")
    return data
