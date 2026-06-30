"""Local Agents SDK session storage helpers."""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any


DEFAULT_RUNTIME_DIR = Path(".runtime")
DEFAULT_SESSION_DB = "agents_sessions.sqlite"


@dataclass(frozen=True)
class SessionSummary:
    session_id: str
    title: str
    created_at: str
    updated_at: str
    message_count: int


@dataclass(frozen=True)
class DisplayMessage:
    role: str
    text: str


def ensure_sessions_dir(runtime_dir: Path | str = DEFAULT_RUNTIME_DIR) -> Path:
    sessions_dir = Path(runtime_dir) / "sessions"
    sessions_dir.mkdir(parents=True, exist_ok=True)
    return sessions_dir


def get_session_db_path(runtime_dir: Path | str = DEFAULT_RUNTIME_DIR) -> Path:
    return ensure_sessions_dir(runtime_dir) / DEFAULT_SESSION_DB


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _title_from_message(message: str) -> str:
    title = " ".join(message.strip().split())
    if not title:
        return "New chat"
    return title[:48] + ("..." if len(title) > 48 else "")


def ensure_session_index(runtime_dir: Path | str = DEFAULT_RUNTIME_DIR) -> Path:
    db_path = get_session_db_path(runtime_dir)
    with sqlite3.connect(db_path) as connection:
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS gamedevagent_sessions (
                session_id TEXT PRIMARY KEY,
                title TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                message_count INTEGER NOT NULL DEFAULT 0
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS game_worker_threads (
                session_id TEXT PRIMARY KEY,
                thread_id TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """
        )
        sync_existing_sdk_sessions(connection)
    return db_path


def get_game_worker_thread_id(
    session_id: str,
    runtime_dir: Path | str = DEFAULT_RUNTIME_DIR,
) -> str | None:
    ensure_session_index(runtime_dir)
    with sqlite3.connect(get_session_db_path(runtime_dir)) as connection:
        row = connection.execute(
            "SELECT thread_id FROM game_worker_threads WHERE session_id = ?",
            (session_id,),
        ).fetchone()
    return None if row is None else str(row[0])


def save_game_worker_thread_id(
    session_id: str,
    thread_id: str,
    runtime_dir: Path | str = DEFAULT_RUNTIME_DIR,
) -> None:
    ensure_session_index(runtime_dir)
    now = _now_iso()
    with sqlite3.connect(get_session_db_path(runtime_dir)) as connection:
        connection.execute(
            """
            INSERT INTO game_worker_threads (session_id, thread_id, created_at, updated_at)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(session_id) DO UPDATE SET
                thread_id = excluded.thread_id,
                updated_at = excluded.updated_at
            """,
            (session_id, thread_id, now, now),
        )


def sync_existing_sdk_sessions(connection: sqlite3.Connection) -> None:
    tables = {
        row[0]
        for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'"
        ).fetchall()
    }
    if "agent_sessions" not in tables:
        return

    session_columns = {
        row[1]
        for row in connection.execute("PRAGMA table_info(agent_sessions)").fetchall()
    }
    session_id_column = next(
        (name for name in ("session_id", "id") if name in session_columns),
        None,
    )
    if session_id_column is None:
        return

    now = _now_iso()
    rows = connection.execute(f"SELECT {session_id_column} FROM agent_sessions").fetchall()
    for row in rows:
        session_id = str(row[0])
        title = get_sdk_session_title(connection, session_id, tables)
        message_count = count_sdk_session_messages(connection, session_id, tables)
        connection.execute(
            """
            INSERT OR IGNORE INTO gamedevagent_sessions
                (session_id, title, created_at, updated_at, message_count)
            VALUES (?, ?, ?, ?, ?)
            """,
            (session_id, title, now, now, message_count),
        )


def count_sdk_session_messages(
    connection: sqlite3.Connection,
    session_id: str,
    tables: set[str],
) -> int:
    if "agent_messages" not in tables:
        return 0
    rows = connection.execute(
        "SELECT message_data FROM agent_messages WHERE session_id = ?",
        (session_id,),
    ).fetchall()
    count = 0
    for row in rows:
        try:
            message = json.loads(str(row[0]))
        except json.JSONDecodeError:
            continue
        if message.get("role") == "user":
            count += 1
    return count


def get_sdk_session_title(
    connection: sqlite3.Connection,
    session_id: str,
    tables: set[str],
) -> str:
    if "agent_messages" not in tables:
        return "Recovered session"
    rows = connection.execute(
        """
        SELECT message_data
        FROM agent_messages
        WHERE session_id = ?
        ORDER BY id ASC
        """,
        (session_id,),
    ).fetchall()
    for row in rows:
        try:
            message = json.loads(str(row[0]))
        except json.JSONDecodeError:
            continue
        if message.get("role") != "user":
            continue
        text = _text_from_content(message.get("content"))
        if text:
            return _title_from_message(text)
    return "Recovered session"


def _text_from_content(content: Any) -> str:
    if isinstance(content, str):
        return content.strip()
    if not isinstance(content, list):
        return ""
    parts: list[str] = []
    for item in content:
        if isinstance(item, str):
            text = item
        elif isinstance(item, dict):
            text = item.get("text") or item.get("output_text")
        else:
            text = None
        if isinstance(text, str) and text:
            parts.append(text)
    return "".join(parts).strip()


def sdk_message_to_display_message(message: dict[str, Any]) -> DisplayMessage | None:
    role = message.get("role")
    if role not in {"user", "assistant"}:
        return None
    if role == "assistant":
        phase = message.get("phase")
        if phase is not None and phase != "final_answer":
            return None
    text = _text_from_content(message.get("content"))
    if not text:
        return None
    return DisplayMessage(role=role, text=text)


def list_display_messages(
    session_id: str,
    runtime_dir: Path | str = DEFAULT_RUNTIME_DIR,
) -> list[DisplayMessage]:
    ensure_session_index(runtime_dir)
    with sqlite3.connect(get_session_db_path(runtime_dir)) as connection:
        tables = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            ).fetchall()
        }
        if "agent_messages" not in tables:
            return []
        rows = connection.execute(
            """
            SELECT message_data
            FROM agent_messages
            WHERE session_id = ?
            ORDER BY id ASC
            """,
            (session_id,),
        ).fetchall()

    messages: list[DisplayMessage] = []
    for row in rows:
        try:
            message = json.loads(str(row[0]))
        except json.JSONDecodeError:
            continue
        display = sdk_message_to_display_message(message)
        if display is not None:
            messages.append(display)
    return messages


def _scrub_image_data_urls(value: Any) -> tuple[Any, bool]:
    if isinstance(value, dict):
        if value.get("type") == "input_image":
            return {
                "type": "input_text",
                "text": "[image omitted from local session storage]",
            }, True
        changed = False
        scrubbed: dict[str, Any] = {}
        for key, item in value.items():
            if key == "image_url" and isinstance(item, str) and item.startswith("data:image/"):
                scrubbed[key] = "[image omitted from local session storage]"
                changed = True
                continue
            scrubbed_item, item_changed = _scrub_image_data_urls(item)
            scrubbed[key] = scrubbed_item
            changed = changed or item_changed
        return scrubbed, changed
    if isinstance(value, list):
        changed = False
        scrubbed_items: list[Any] = []
        for item in value:
            scrubbed_item, item_changed = _scrub_image_data_urls(item)
            scrubbed_items.append(scrubbed_item)
            changed = changed or item_changed
        return scrubbed_items, changed
    return value, False


def scrub_session_image_data_urls(
    session_id: str,
    runtime_dir: Path | str = DEFAULT_RUNTIME_DIR,
) -> int:
    ensure_session_index(runtime_dir)
    scrubbed_count = 0
    with sqlite3.connect(get_session_db_path(runtime_dir)) as connection:
        tables = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            ).fetchall()
        }
        if "agent_messages" not in tables:
            return 0
        rows = connection.execute(
            "SELECT rowid, message_data FROM agent_messages WHERE session_id = ?",
            (session_id,),
        ).fetchall()
        for rowid, raw_message in rows:
            try:
                message = json.loads(str(raw_message))
            except json.JSONDecodeError:
                continue
            scrubbed_message, changed = _scrub_image_data_urls(message)
            if not changed:
                continue
            connection.execute(
                "UPDATE agent_messages SET message_data = ? WHERE rowid = ?",
                (json.dumps(scrubbed_message, ensure_ascii=False), rowid),
            )
            scrubbed_count += 1
    return scrubbed_count


def create_session_record(
    session_id: str,
    title: str = "New chat",
    runtime_dir: Path | str = DEFAULT_RUNTIME_DIR,
) -> SessionSummary:
    ensure_session_index(runtime_dir)
    now = _now_iso()
    with sqlite3.connect(get_session_db_path(runtime_dir)) as connection:
        connection.execute(
            """
            INSERT OR IGNORE INTO gamedevagent_sessions
                (session_id, title, created_at, updated_at, message_count)
            VALUES (?, ?, ?, ?, 0)
            """,
            (session_id, title, now, now),
        )
    return get_session_summary(session_id, runtime_dir)


def record_session_activity(
    session_id: str,
    message: str,
    runtime_dir: Path | str = DEFAULT_RUNTIME_DIR,
) -> SessionSummary:
    ensure_session_index(runtime_dir)
    now = _now_iso()
    title = _title_from_message(message)
    with sqlite3.connect(get_session_db_path(runtime_dir)) as connection:
        connection.execute(
            """
            INSERT INTO gamedevagent_sessions
                (session_id, title, created_at, updated_at, message_count)
            VALUES (?, ?, ?, ?, 1)
            ON CONFLICT(session_id) DO UPDATE SET
                title = CASE
                    WHEN gamedevagent_sessions.title IN ('New chat', 'Recovered session')
                    THEN excluded.title
                    ELSE gamedevagent_sessions.title
                END,
                updated_at = excluded.updated_at,
                message_count = gamedevagent_sessions.message_count + 1
            """,
            (session_id, title, now, now),
        )
    return get_session_summary(session_id, runtime_dir)


def get_session_summary(
    session_id: str,
    runtime_dir: Path | str = DEFAULT_RUNTIME_DIR,
) -> SessionSummary:
    ensure_session_index(runtime_dir)
    with sqlite3.connect(get_session_db_path(runtime_dir)) as connection:
        row = connection.execute(
            """
            SELECT session_id, title, created_at, updated_at, message_count
            FROM gamedevagent_sessions
            WHERE session_id = ?
            """,
            (session_id,),
        ).fetchone()
    if row is None:
        return create_session_record(session_id, runtime_dir=runtime_dir)
    return SessionSummary(*row)


def list_session_summaries(
    runtime_dir: Path | str = DEFAULT_RUNTIME_DIR,
) -> list[SessionSummary]:
    ensure_session_index(runtime_dir)
    with sqlite3.connect(get_session_db_path(runtime_dir)) as connection:
        rows = connection.execute(
            """
            SELECT session_id, title, created_at, updated_at, message_count
            FROM gamedevagent_sessions
            ORDER BY updated_at DESC
            """
        ).fetchall()
    return [SessionSummary(*row) for row in rows]


def delete_session(
    session_id: str,
    runtime_dir: Path | str = DEFAULT_RUNTIME_DIR,
) -> None:
    ensure_session_index(runtime_dir)
    with sqlite3.connect(get_session_db_path(runtime_dir)) as connection:
        tables = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            ).fetchall()
        }
        if "agent_messages" in tables:
            connection.execute("DELETE FROM agent_messages WHERE session_id = ?", (session_id,))
        if "agent_sessions" in tables:
            session_columns = {
                row[1]
                for row in connection.execute("PRAGMA table_info(agent_sessions)").fetchall()
            }
            session_id_column = next(
                (name for name in ("session_id", "id") if name in session_columns),
                None,
            )
            if session_id_column is not None:
                connection.execute(
                    f"DELETE FROM agent_sessions WHERE {session_id_column} = ?",
                    (session_id,),
                )
        connection.execute("DELETE FROM game_worker_threads WHERE session_id = ?", (session_id,))
        connection.execute("DELETE FROM gamedevagent_sessions WHERE session_id = ?", (session_id,))


def create_cli_session(
    session_id: str,
    runtime_dir: Path | str = DEFAULT_RUNTIME_DIR,
) -> Any:
    from agents import SQLiteSession

    db_path = get_session_db_path(runtime_dir)
    try:
        return SQLiteSession(session_id, str(db_path))
    except TypeError:
        return SQLiteSession(session_id=session_id, db_path=str(db_path))
