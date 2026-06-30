"""Game worker tool backed by Codex app-server."""

from __future__ import annotations

import json
import os
from typing import Any

from agents import FunctionTool

from agent.session_store import get_game_worker_thread_id, save_game_worker_thread_id
from app.request_cancellation import is_request_cancelled
from audit import event_logger
from codex.app_server_client import (
    CodexAppServerCancelled,
    CodexAppServerClient,
    CodexAppServerError,
    get_codex_model,
)
from tools.workspace_guard import workspace_boundary_error
from tools.worker_progress import (
    finish_worker_progress,
    start_worker_progress,
    update_worker_progress,
)


WORKER_DEBUG_EVENTS_ENV = "GAMEDEVAGENT_WORKER_DEBUG_EVENTS"


GAME_WORKER_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "prompt": {
            "type": "string",
            "description": "Concrete implementation task for the worker.",
        },
        "cwd": {
            "type": "string",
            "description": "Target project directory. Must be explicit.",
        },
        "sandbox": {
            "type": "string",
            "enum": ["read-only", "workspace-write", "danger-full-access"],
            "description": "Codex sandbox mode.",
        },
        "approval_policy": {
            "type": "string",
            "enum": ["untrusted", "on-failure", "on-request", "never"],
            "description": "Codex approval policy.",
        },
        "model": {
            "type": "string",
            "description": "Optional Codex model override.",
        },
        "force_new_thread": {
            "type": "boolean",
            "description": "Start a fresh worker thread.",
        },
        "developer_instructions": {
            "type": "string",
            "description": "Optional extra instructions for Codex.",
        },
        "allow_agent_workspace": {
            "type": "boolean",
            "description": "Set true only for GameDevAgent internal maintenance.",
        },
    },
    "required": ["prompt"],
}


def worker_debug_events_enabled() -> bool:
    value = os.getenv(WORKER_DEBUG_EVENTS_ENV, "").strip().lower()
    return value in {"1", "true", "yes", "on"}


def progress_label(message: dict[str, Any]) -> str | None:
    method = str(message.get("method") or "")
    if method == "initialize":
        return "Starting Codex"
    if method in {"thread/start", "thread/resume"}:
        return "Starting worker thread"
    if method == "turn/start":
        return "Worker started"
    if method == "turn/completed":
        return "Worker completed"
    if method == "error":
        return "Worker error"
    return None


def build_game_worker_tool(session_id: str, request_id: str | None = None) -> FunctionTool:
    async def invoke(_context: Any, raw_input: str) -> str:
        try:
            payload = json.loads(raw_input or "{}")
        except json.JSONDecodeError as exc:
            raise ValueError("game_worker input must be valid JSON.") from exc

        prompt = str(payload.get("prompt") or "").strip()
        if not prompt:
            raise ValueError("game_worker requires a non-empty prompt.")

        cwd = payload.get("cwd")
        sandbox = str(payload.get("sandbox") or "workspace-write")
        approval_policy = str(payload.get("approval_policy") or "never")
        model = str(payload.get("model") or get_codex_model())
        force_new_thread = bool(payload.get("force_new_thread") or False)
        allow_agent_workspace = bool(payload.get("allow_agent_workspace") or False)
        developer_instructions = payload.get("developer_instructions")
        if developer_instructions is not None:
            developer_instructions = str(developer_instructions)

        boundary_error = workspace_boundary_error(
            cwd=str(cwd) if cwd else None,
            allow_agent_workspace=allow_agent_workspace,
            tool_name="game_worker",
        )
        if boundary_error:
            return json.dumps(
                {
                    "ok": False,
                    "error": boundary_error,
                    "error_type": "WorkspaceBoundaryError",
                    "recoverable": True,
                },
                ensure_ascii=False,
            )

        previous_thread_id = get_game_worker_thread_id(session_id)
        debug_events = worker_debug_events_enabled()
        start_worker_progress(session_id, "game_worker", "Starting game_worker")

        def record_progress(message: dict[str, Any]) -> None:
            label = progress_label(message)
            if label:
                update_worker_progress(session_id, worker="game_worker", label=label)
                print(f"[game_worker] {label}")
            if debug_events:
                event_logger.write(
                    event_type="game_worker_debug_event",
                    summary="Raw Codex app-server event.",
                    session_id=session_id,
                    metadata={"method": message.get("method")},
                )

        event_logger.write(
            event_type="game_worker_request",
            summary="Top orchestrator invoked game_worker.",
            session_id=session_id,
            metadata={
                "previous_thread_id": previous_thread_id,
                "force_new_thread": force_new_thread,
                "cwd": cwd,
                "sandbox": sandbox,
                "approval_policy": approval_policy,
                "model": model,
                "prompt_length": len(prompt),
            },
        )

        def is_cancelled() -> bool:
            return bool(request_id and is_request_cancelled(session_id, request_id))

        try:
            async with CodexAppServerClient(progress_callback=record_progress) as client:
                client.cancel_callback = is_cancelled if request_id else None
                result = await client.start_or_resume_thread(
                    prompt=prompt,
                    thread_id=previous_thread_id,
                    cwd=str(cwd) if cwd else None,
                    model=model,
                    sandbox=sandbox,
                    approval_policy=approval_policy,
                    force_new_thread=force_new_thread,
                    developer_instructions=developer_instructions,
                )
        except CodexAppServerCancelled as exc:
            finish_worker_progress(
                session_id,
                worker="game_worker",
                label="game_worker stopped",
                status="cancelled",
            )
            return json.dumps(
                {"ok": False, "error": str(exc), "error_type": "Cancelled"},
                ensure_ascii=False,
            )
        except CodexAppServerError as exc:
            finish_worker_progress(
                session_id,
                worker="game_worker",
                label="game_worker failed",
                status="failed",
            )
            event_logger.write(
                event_type="game_worker_error",
                summary="game_worker failed.",
                session_id=session_id,
                metadata={"error": str(exc)[:2000]},
            )
            return json.dumps(
                {"ok": False, "error": str(exc), "error_type": type(exc).__name__},
                ensure_ascii=False,
            )

        save_game_worker_thread_id(session_id, result.thread_id)
        finish_worker_progress(
            session_id,
            worker="game_worker",
            label="game_worker completed",
            status="completed",
        )
        response = {
            "ok": True,
            "thread_id": result.thread_id,
            "previous_thread_id": previous_thread_id,
            "resumed": result.resumed,
            "started_new_thread": result.started_new_thread,
            "final_response": result.final_response,
        }
        event_logger.write(
            event_type="game_worker_response",
            summary="game_worker returned.",
            session_id=session_id,
            metadata={**response, "response_length": len(result.final_response)},
        )
        return json.dumps(response, ensure_ascii=False)

    return FunctionTool(
        name="game_worker",
        description=(
            "Implementation worker. Use only for Python/code script generation or "
            "modification, tests/checks for those scripts, or image generation. "
            "Do not use for game design, story, dialogue, cases, levels, or creative JSON edits."
        ),
        params_json_schema=GAME_WORKER_SCHEMA,
        on_invoke_tool=invoke,
        strict_json_schema=False,
    )
