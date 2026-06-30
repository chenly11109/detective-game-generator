"""Workspace boundary checks for GameDevAgent tools."""

from __future__ import annotations

from pathlib import Path


AGENT_ROOT = Path(__file__).resolve().parents[1]


def _resolve_path(value: str | None) -> Path | None:
    if value is None or not str(value).strip():
        return None
    try:
        return Path(value).expanduser().resolve()
    except OSError:
        return Path(value).expanduser().absolute()


def is_agent_workspace(cwd: str | None) -> bool:
    path = _resolve_path(cwd)
    if path is None:
        return False
    return path == AGENT_ROOT.resolve()


def workspace_boundary_error(
    *,
    cwd: str | None,
    allow_agent_workspace: bool = False,
    tool_name: str,
) -> str | None:
    if cwd is None or not str(cwd).strip():
        return (
            f"{tool_name} requires an explicit target cwd. "
            "The GameDevAgent repository is not the default user project workspace. "
            "This is a recoverable workspace-boundary result: ask the user for "
            "the target project path, then retry with that path as cwd."
        )

    if is_agent_workspace(cwd) and not allow_agent_workspace:
        return (
            f"{tool_name} refused to use the GameDevAgent repository as cwd. "
            "GameDevAgent's repo is only for internal maintenance. "
            "This is recoverable: ask the user for the actual target project "
            "path, or set allow_agent_workspace only when the user explicitly "
            "asks to inspect or modify GameDevAgent itself."
        )

    return None
