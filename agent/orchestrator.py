"""Top orchestrator factory."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from agents import Agent
from dotenv import load_dotenv

from agent.instructions import TOP_ORCHESTRATOR_INSTRUCTIONS
from tools import build_orchestrator_tools


DEFAULT_MODEL = "gpt-5.4-mini"
MODEL_ENV = "GAMEDEVAGENT_ORCHESTRATOR_MODEL"
PROJECT_ROOT = Path(__file__).resolve().parents[1]
GAME_WORKER_SKILL = PROJECT_ROOT / "skills" / "game_worker" / "SKILL.md"
USER_SKILL_DIR = PROJECT_ROOT / "userData" / "skills"
USER_MEMORY_DIR = PROJECT_ROOT / "userData" / "memory"
USER_DATA_SUFFIXES = {".md", ".txt"}
MAX_USER_DATA_CHARS = 50_000


load_dotenv()


def get_orchestrator_model() -> str:
    return (
        os.getenv(MODEL_ENV, "").strip()
        or os.getenv("DEVPILOT_PM_MODEL", "").strip()
        or DEFAULT_MODEL
    )


def load_game_worker_skill() -> str:
    if not GAME_WORKER_SKILL.exists():
        return ""
    return GAME_WORKER_SKILL.read_text(encoding="utf-8").strip()


def _load_user_data_files(directory: Path, label: str) -> list[str]:
    if not directory.exists():
        return []

    entries: list[str] = []
    for path in sorted(directory.rglob("*")):
        if not path.is_file() or path.suffix.lower() not in USER_DATA_SUFFIXES:
            continue
        try:
            content = path.read_text(encoding="utf-8").strip()
        except UnicodeDecodeError:
            continue
        if not content:
            continue
        relative_path = path.relative_to(PROJECT_ROOT).as_posix()
        entries.append(f"## {label}: {relative_path}\n\n{content}")
    return entries


def load_user_context_guides() -> str:
    entries = [
        *_load_user_data_files(USER_SKILL_DIR, "User-defined GameDevAgent skill"),
        *_load_user_data_files(USER_MEMORY_DIR, "User-defined GameDevAgent memory"),
    ]
    content = "\n\n".join(entries).strip()
    if len(content) > MAX_USER_DATA_CHARS:
        return content[:MAX_USER_DATA_CHARS].rstrip()
    return content


def build_top_orchestrator(
    *,
    session_id: str,
    request_id: str | None = None,
    tools: list[Any] | None = None,
    model: str | None = None,
) -> Agent:
    instructions = TOP_ORCHESTRATOR_INSTRUCTIONS
    worker_skill = load_game_worker_skill()
    if worker_skill:
        instructions = f"{instructions}\n\nGame worker guide:\n\n{worker_skill}"
    user_context = load_user_context_guides()
    if user_context:
        instructions = (
            f"{instructions}\n\nUser-defined skills and memory:\n\n{user_context}"
        )

    return Agent(
        name="GameDevAgent Top Orchestrator",
        instructions=instructions,
        tools=build_orchestrator_tools(session_id, request_id=request_id) if tools is None else tools,
        model=model or get_orchestrator_model(),
    )
