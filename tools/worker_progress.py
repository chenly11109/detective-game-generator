"""In-memory worker progress state."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from threading import Lock
from typing import Any


@dataclass(frozen=True)
class WorkerProgress:
    session_id: str
    worker: str
    label: str
    status: str
    sequence: int
    event_count: int
    started_at: str
    updated_at: str
    active: bool

    def model_dump(self) -> dict[str, Any]:
        return asdict(self)


_LOCK = Lock()
_PROGRESS_BY_SESSION: dict[str, WorkerProgress] = {}


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


def start_worker_progress(session_id: str, worker: str, label: str) -> WorkerProgress:
    now = _now_iso()
    progress = WorkerProgress(
        session_id=session_id,
        worker=worker,
        label=label,
        status="running",
        sequence=1,
        event_count=0,
        started_at=now,
        updated_at=now,
        active=True,
    )
    with _LOCK:
        _PROGRESS_BY_SESSION[session_id] = progress
    return progress


def update_worker_progress(
    session_id: str,
    *,
    worker: str,
    label: str,
    status: str = "running",
    active: bool = True,
) -> WorkerProgress:
    now = _now_iso()
    with _LOCK:
        previous = _PROGRESS_BY_SESSION.get(session_id)
        progress = WorkerProgress(
            session_id=session_id,
            worker=worker,
            label=label,
            status=status,
            sequence=(previous.sequence + 1) if previous else 1,
            event_count=(previous.event_count + 1) if previous else 1,
            started_at=previous.started_at if previous else now,
            updated_at=now,
            active=active,
        )
        _PROGRESS_BY_SESSION[session_id] = progress
    return progress


def finish_worker_progress(
    session_id: str,
    *,
    worker: str,
    label: str,
    status: str,
) -> WorkerProgress:
    return update_worker_progress(
        session_id,
        worker=worker,
        label=label,
        status=status,
        active=False,
    )


def get_worker_progress(session_id: str) -> WorkerProgress | None:
    with _LOCK:
        return _PROGRESS_BY_SESSION.get(session_id)
