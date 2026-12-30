"""Bearer-token checks shared by the auth middleware and public health.

The middleware in :mod:`backend.app` and the public ``/v1/health`` route must
agree on what "authenticated" means (ADR-0011), so the comparison lives here
once. Resource tickets are a separate, single-use credential and are not part
of this check.
"""

from __future__ import annotations

import os
import re
import secrets
from typing import Literal

from fastapi import Request

TOKEN_ENV_VAR = "BEEBOX_API_TOKEN"
_BEARER_PREFIX = "Bearer "


def configured_token() -> str:
    """The token the deployment configured, or ``""`` for loopback development."""
    return os.environ.get(TOKEN_ENV_VAR, "").strip()


def supplied_bearer_token(request: Request) -> str:
    """The token from ``Authorization: Bearer ...``, or ``""`` when absent."""
    authorization = request.headers.get("authorization", "")
    if authorization.startswith(_BEARER_PREFIX):
        return authorization[len(_BEARER_PREFIX) :]
    return ""


def authorization_matches(supplied: str, expected: str) -> bool:
    """Constant-time comparison that tolerates non-ASCII header values."""
    return bool(supplied) and secrets.compare_digest(
        supplied.encode("utf-8"), expected.encode("utf-8")
    )


def business_token() -> str:
    return os.environ.get("BEEBOX_BUSINESS_TOKEN", "").strip()


def validate_credentials() -> None:
    for key in (TOKEN_ENV_VAR, "BEEBOX_BUSINESS_TOKEN"):
        if key in os.environ and not os.environ[key].strip():
            raise RuntimeError(f"{key} must not be empty")
    if authorization_matches(business_token(), configured_token()):
        raise RuntimeError("BEEBOX_BUSINESS_TOKEN must differ from BEEBOX_API_TOKEN")


def bearer_role(request: Request) -> Literal["admin", "business"] | None:
    """Preserve the original operator credential. Never infer an operator."""
    supplied = supplied_bearer_token(request)
    if authorization_matches(supplied, business_token()):
        return "business"
    if authorization_matches(supplied, configured_token()):
        return "admin"
    return None


def is_authenticated(request: Request) -> bool:
    return bearer_role(request) is not None


# Allow only the documented business operations. New routes default to admin.
_BUSINESS_PATHS = {
    "GET": re.compile(
        r"/v1/(?:errors|capabilities|queue|files(?:/[^/]+(?:/content)?)?"
        r"|jobs(?:/[^/]+(?:/result|/events|/exports/[^/]+)?)?)"
    ),
    "HEAD": re.compile(r"/v1/files/[^/]+/content"),
    "POST": re.compile(r"/v1/(?:files|jobs|jobs/[^/]+/retry|resource-tickets)"),
}


def is_business_route(method: str, path: str) -> bool:
    pattern = _BUSINESS_PATHS.get(method)
    return pattern is not None and pattern.fullmatch(path) is not None


def allows_local_business() -> bool:
    """Legacy development only. The bind guard still requires a token off loopback."""
    return TOKEN_ENV_VAR not in os.environ and "BEEBOX_BUSINESS_TOKEN" not in os.environ
