"""Append-only JSONL operation logger for GameDevAgent."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


DEFAULT_RUNTIME_DIR = Path(".runtime")
DEFAULT_LOG_FILE = "gamedevagent.jsonl"


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass
class LogEvent:
    event_type: str
    summary: str
    session_id: str | None = None
    task_id: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)
    timestamp: str = field(default_factory=utc_now_iso)


class EventLogger:
    def __init__(self, runtime_dir: Path | str = DEFAULT_RUNTIME_DIR) -> None:
        self.runtime_dir = Path(runtime_dir)
        self.logs_dir = self.runtime_dir / "logs"
        self.log_path = self.logs_dir / DEFAULT_LOG_FILE

    def write(
        self,
        *,
        event_type: str,
        summary: str,
        session_id: str | None = None,
        task_id: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> LogEvent:
        event = LogEvent(
            event_type=event_type,
            summary=summary,
            session_id=session_id,
            task_id=task_id,
            metadata=metadata or {},
        )
        self.logs_dir.mkdir(parents=True, exist_ok=True)
        with self.log_path.open("a", encoding="utf-8") as log_file:
            log_file.write(json.dumps(asdict(event), ensure_ascii=False) + "\n")
        return event


event_logger = EventLogger()
