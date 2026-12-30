"""Short-lived, path-scoped tickets for headerless downloads.

A browser or media player that cannot send an ``Authorization`` header asks an
authenticated endpoint (``POST /v1/resource-tickets``) for a ticket, then
presents it as ``resource_ticket`` on the exact path it was issued for. Tickets
are random, kept in memory, single use, valid for 60 seconds and scoped to one
path and method, so they cannot be replayed against another resource
(ADR-0011). Ticket #56 removed the legacy long-lived audio tickets together
with the ``/tasks/{id}/audio`` route.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
import re
import secrets
import threading
import time

from backend.services.exports import normalize_export_format

DOWNLOAD_TICKET_TTL_SECONDS = 60
DOWNLOAD_METHODS = ("GET", "HEAD")
MAX_TICKETS = 256
MAX_PATH_LENGTH = 512


@dataclass(frozen=True)
class ResourceTicketGrant:
    ticket: str
    path: str
    method: str
    expires_at: datetime


@dataclass
class _Ticket:
    path: str
    method: str
    expires_monotonic: float


_lock = threading.Lock()
_tickets: dict[str, _Ticket] = {}


def _purge_expired_locked(now: float) -> None:
    expired = [token for token, item in _tickets.items() if item.expires_monotonic <= now]
    for token in expired:
        _tickets.pop(token, None)


def _download_allowed(path: str, method: str) -> bool:
    if method in DOWNLOAD_METHODS and re.fullmatch(r"/v1/files/[A-Za-z0-9_-]+/content", path):
        return True
    if method != "GET":
        return False
    export = re.fullmatch(r"/v1/jobs/[A-Za-z0-9_-]+/exports/([A-Za-z]+)", path)
    # Validate the format only. The ticket stays bound to the original path.
    return export is not None and normalize_export_format(export.group(1)) is not None


def _validated_scope(path: str, method: str) -> tuple[str, str]:
    if not isinstance(path, str) or len(path) > MAX_PATH_LENGTH or not _download_allowed(path, method):
        raise ValueError("Resource tickets only cover file content or a job export")
    return path, method


def issue_download_ticket(path: str, *, method: str = "GET") -> ResourceTicketGrant:
    """Issue the single-use, 60 second ticket used by ``/v1`` downloads."""
    path, method = _validated_scope(path, method)
    token = secrets.token_urlsafe(32)
    now = time.monotonic()
    expires = now + DOWNLOAD_TICKET_TTL_SECONDS
    with _lock:
        _purge_expired_locked(now)
        if len(_tickets) >= MAX_TICKETS:
            oldest = min(_tickets, key=lambda item: _tickets[item].expires_monotonic)
            _tickets.pop(oldest, None)
        _tickets[token] = _Ticket(path=path, method=method, expires_monotonic=expires)
    return ResourceTicketGrant(
        ticket=token,
        path=path,
        method=method,
        expires_at=datetime.now(UTC) + timedelta(seconds=DOWNLOAD_TICKET_TTL_SECONDS),
    )


def consume(ticket: str, path: str, method: str) -> bool:
    """Accept a v1 download ticket exactly once for its path and method."""
    if not ticket or not _download_allowed(path, method):
        return False
    now = time.monotonic()
    with _lock:
        _purge_expired_locked(now)
        item = _tickets.get(ticket)
        if item is None:
            return False
        if item.method != method or item.path != path:
            return False
        _tickets.pop(ticket, None)
        return True


def clear() -> None:
    with _lock:
        _tickets.clear()
