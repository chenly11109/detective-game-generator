"""In-memory cancellation state for active CLI/API requests."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from threading import Lock
from uuid import uuid4


@dataclass(frozen=True)
class ActiveRequest:
    session_id: str
    request_id: str
    cancelled: bool
    started_at: str
    cancelled_at: str | None = None


_LOCK = Lock()
_ACTIVE_BY_SESSION: dict[str, ActiveRequest] = {}


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


def start_request(session_id: str) -> ActiveRequest:
    request = ActiveRequest(
        session_id=session_id,
        request_id=f"req_{uuid4().hex}",
        cancelled=False,
        started_at=_now_iso(),
    )
    with _LOCK:
        _ACTIVE_BY_SESSION[session_id] = request
    return request


def cancel_request(session_id: str) -> ActiveRequest | None:
    with _LOCK:
        request = _ACTIVE_BY_SESSION.get(session_id)
        if request is None:
            return None
        cancelled = ActiveRequest(
            session_id=request.session_id,
            request_id=request.request_id,
            cancelled=True,
            started_at=request.started_at,
            cancelled_at=_now_iso(),
        )
        _ACTIVE_BY_SESSION[session_id] = cancelled
        return cancelled


def is_request_cancelled(session_id: str, request_id: str) -> bool:
    with _LOCK:
        request = _ACTIVE_BY_SESSION.get(session_id)
        return bool(request and request.request_id == request_id and request.cancelled)


def finish_request(session_id: str, request_id: str) -> None:
    with _LOCK:
        request = _ACTIVE_BY_SESSION.get(session_id)
        if request and request.request_id == request_id:
            _ACTIVE_BY_SESSION.pop(session_id, None)
