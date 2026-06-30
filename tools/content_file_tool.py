"""Top orchestrator file tool for non-code game content."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from agents import FunctionTool

from tools.workspace_guard import workspace_boundary_error


CONTENT_SUFFIXES = {".json", ".md", ".txt", ".yaml", ".yml"}

CONTENT_FILE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "action": {
            "type": "string",
            "enum": ["read", "write"],
            "description": "Read or write a non-code game content file.",
        },
        "cwd": {
            "type": "string",
            "description": "Target project directory.",
        },
        "path": {
            "type": "string",
            "description": "Relative path inside cwd.",
        },
        "content": {
            "type": "string",
            "description": "File content for write actions.",
        },
        "allow_agent_workspace": {
            "type": "boolean",
            "description": "Set true only for GameDevAgent internal maintenance.",
        },
    },
    "required": ["action", "cwd", "path"],
}


def _resolve_content_path(cwd: str, path_text: str) -> Path:
    base = Path(cwd).expanduser().resolve()
    path = Path(path_text)
    if path.is_absolute():
        target = path.expanduser().resolve()
    else:
        target = (base / path).resolve()
    if base != target and base not in target.parents:
        raise ValueError("content_file path must stay inside cwd.")
    if target.suffix.lower() not in CONTENT_SUFFIXES:
        raise ValueError(
            "content_file only supports non-code content files: "
            + ", ".join(sorted(CONTENT_SUFFIXES))
        )
    return target


def build_content_file_tool() -> FunctionTool:
    async def invoke(_context: Any, raw_input: str) -> str:
        payload = json.loads(raw_input or "{}")
        action = str(payload.get("action") or "").strip()
        cwd = str(payload.get("cwd") or "").strip()
        path_text = str(payload.get("path") or "").strip()
        allow_agent_workspace = bool(payload.get("allow_agent_workspace") or False)

        boundary_error = workspace_boundary_error(
            cwd=cwd,
            allow_agent_workspace=allow_agent_workspace,
            tool_name="content_file",
        )
        if boundary_error:
            return json.dumps({"ok": False, "error": boundary_error}, ensure_ascii=False)

        try:
            target = _resolve_content_path(cwd, path_text)
            if action == "read":
                return json.dumps(
                    {
                        "ok": True,
                        "path": str(target),
                        "content": target.read_text(encoding="utf-8"),
                    },
                    ensure_ascii=False,
                )
            if action == "write":
                content = str(payload.get("content") or "")
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(content, encoding="utf-8")
                return json.dumps(
                    {"ok": True, "path": str(target), "bytes": len(content.encode("utf-8"))},
                    ensure_ascii=False,
                )
        except Exception as exc:
            return json.dumps(
                {"ok": False, "error": str(exc), "error_type": type(exc).__name__},
                ensure_ascii=False,
            )

        return json.dumps(
            {"ok": False, "error": f"Unsupported action: {action}"},
            ensure_ascii=False,
        )

    return FunctionTool(
        name="content_file",
        description=(
            "Read or write non-code game content files such as JSON, Markdown, TXT, "
            "YAML, cases, dialogue, levels, and design notes. Do not use for Python "
            "or source code."
        ),
        params_json_schema=CONTENT_FILE_SCHEMA,
        on_invoke_tool=invoke,
        strict_json_schema=False,
    )
