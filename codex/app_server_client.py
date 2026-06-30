"""Minimal Codex app-server JSON-RPC client."""

from __future__ import annotations

import asyncio
import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable


DEFAULT_CODEX_MODEL = "gpt-5.5"
CODEX_MODEL_ENV = "GAMEDEVAGENT_CODEX_MODEL"
CODEX_COMMAND = "codex"
APP_SERVER_ARGS = ["app-server", "--stdio"]
DEFAULT_TIMEOUT_SECONDS = 300
DEFAULT_STREAM_LIMIT_BYTES = 64 * 1024 * 1024
CODEX_ENV_KEYS_TO_REMOVE = {
    "OPENAI_API_KEY",
    "OPENAI_BASE_URL",
    "OPENAI_API_BASE",
    "OPENAI_ORG_ID",
    "OPENAI_ORGANIZATION",
    "OPENAI_PROJECT",
}


class CodexAppServerError(RuntimeError):
    """Raised when Codex app-server cannot complete a request."""


class CodexAppServerCancelled(RuntimeError):
    """Raised when the user cancels an active Codex app-server request."""


@dataclass(frozen=True)
class CodexTurnResult:
    thread_id: str
    final_response: str
    resumed: bool
    started_new_thread: bool
    turn: dict[str, Any] | None = None


def get_codex_model() -> str:
    return (
        os.getenv(CODEX_MODEL_ENV, "").strip()
        or os.getenv("DEVPILOT_CODEX_MODEL", "").strip()
        or DEFAULT_CODEX_MODEL
    )


class CodexAppServerClient:
    def __init__(
        self,
        timeout_seconds: int = DEFAULT_TIMEOUT_SECONDS,
        stream_limit_bytes: int = DEFAULT_STREAM_LIMIT_BYTES,
        progress_callback: Callable[[dict[str, Any]], None] | None = None,
        cancel_callback: Callable[[], bool] | None = None,
    ) -> None:
        self.timeout_seconds = timeout_seconds
        self.stream_limit_bytes = stream_limit_bytes
        self.progress_callback = progress_callback
        self.cancel_callback = cancel_callback
        self._next_id = 1
        self._process: asyncio.subprocess.Process | None = None
        self._stderr_parts: list[str] = []
        self._stderr_task: asyncio.Task[None] | None = None

    async def __aenter__(self) -> "CodexAppServerClient":
        env = self._build_child_env()
        self._process = await asyncio.create_subprocess_exec(
            CODEX_COMMAND,
            *APP_SERVER_ARGS,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            env=env,
            limit=self.stream_limit_bytes,
        )
        self._stderr_task = asyncio.create_task(self._read_stderr())
        await self._initialize()
        return self

    def _build_child_env(self) -> dict[str, str]:
        env = os.environ.copy()
        for key in CODEX_ENV_KEYS_TO_REMOVE:
            env.pop(key, None)
        return env

    async def __aexit__(self, *_exc: object) -> None:
        await self.close()

    async def close(self) -> None:
        process = self._process
        if process is None:
            return

        if process.returncode is None:
            process.terminate()
            try:
                await asyncio.wait_for(process.wait(), timeout=5)
            except TimeoutError:
                process.kill()
                await process.wait()

        if self._stderr_task is not None:
            try:
                await asyncio.wait_for(self._stderr_task, timeout=2)
            except TimeoutError:
                self._stderr_task.cancel()

    async def start_or_resume_thread(
        self,
        *,
        prompt: str,
        thread_id: str | None,
        cwd: str | None,
        image_paths: list[str] | None = None,
        model: str | None = None,
        sandbox: str = "workspace-write",
        approval_policy: str = "never",
        force_new_thread: bool = False,
        developer_instructions: str | None = None,
    ) -> CodexTurnResult:
        requested_resume = bool(thread_id and not force_new_thread)
        if requested_resume:
            thread_result = await self._request(
                "thread/resume",
                self._thread_params(
                    thread_id=thread_id,
                    cwd=cwd,
                    model=model,
                    sandbox=sandbox,
                    approval_policy=approval_policy,
                    developer_instructions=developer_instructions,
                ),
            )
            current_thread_id = self._extract_thread_id(thread_result) or thread_id
        else:
            thread_result = await self._request(
                "thread/start",
                self._thread_params(
                    cwd=cwd,
                    model=model,
                    sandbox=sandbox,
                    approval_policy=approval_policy,
                    developer_instructions=developer_instructions,
                ),
            )
            current_thread_id = self._extract_thread_id(thread_result)

        if not current_thread_id:
            raise CodexAppServerError("Codex app-server did not return a thread id.")

        turn = await self._run_turn(
            thread_id=current_thread_id,
            prompt=prompt,
            image_paths=image_paths,
            cwd=cwd,
            model=model,
            approval_policy=approval_policy,
            sandbox=sandbox,
        )
        return CodexTurnResult(
            thread_id=current_thread_id,
            final_response=turn["final_response"],
            resumed=requested_resume,
            started_new_thread=not requested_resume,
            turn=turn.get("turn"),
        )

    async def _initialize(self) -> None:
        await self._request(
            "initialize",
            {
                "clientInfo": {
                    "name": "gamedevagent",
                    "title": "GameDevAgent",
                    "version": "0.1.0",
                },
                "capabilities": {"experimentalApi": True},
            },
        )
        await self._notify("initialized", {})

    def _thread_params(
        self,
        *,
        cwd: str | None,
        model: str | None,
        sandbox: str,
        approval_policy: str,
        thread_id: str | None = None,
        developer_instructions: str | None = None,
    ) -> dict[str, Any]:
        params: dict[str, Any] = {
            "model": model or get_codex_model(),
            "approvalPolicy": approval_policy,
            "sandbox": sandbox,
        }
        if cwd:
            params["cwd"] = str(Path(cwd))
        if thread_id:
            params["threadId"] = thread_id
        if developer_instructions:
            params["developerInstructions"] = developer_instructions
        return params

    async def _run_turn(
        self,
        *,
        thread_id: str,
        prompt: str,
        image_paths: list[str] | None,
        cwd: str | None,
        model: str | None,
        approval_policy: str,
        sandbox: str,
    ) -> dict[str, Any]:
        params: dict[str, Any] = {
            "threadId": thread_id,
            "input": self._turn_input(prompt, image_paths),
            "model": model or get_codex_model(),
            "approvalPolicy": approval_policy,
        }
        if cwd:
            params["cwd"] = str(Path(cwd))
        params["sandboxPolicy"] = self._sandbox_policy(sandbox)

        await self._request("turn/start", params)

        final_parts: list[str] = []
        completed_turn: dict[str, Any] | None = None
        while True:
            message = await self._read_message()
            method = message.get("method")
            payload = message.get("params") or {}
            self._emit_progress(message)

            if method == "item/agentMessage/delta":
                delta = payload.get("delta")
                if isinstance(delta, str):
                    final_parts.append(delta)
                continue

            if method == "item/completed":
                item = payload.get("item") or {}
                if item.get("type") == "agentMessage" and isinstance(item.get("text"), str):
                    final_parts = [item["text"]]
                continue

            if method == "turn/completed":
                completed_turn = payload.get("turn")
                if isinstance(completed_turn, dict) and completed_turn.get("error"):
                    raise CodexAppServerError(str(completed_turn["error"]))
                break

            if method == "error":
                raise CodexAppServerError(str(payload))

        return {
            "final_response": "".join(final_parts).strip(),
            "turn": completed_turn,
        }

    @staticmethod
    def _turn_input(prompt: str, image_paths: list[str] | None = None) -> list[dict[str, Any]]:
        input_items: list[dict[str, Any]] = [{"type": "text", "text": prompt}]
        for image_path in image_paths or []:
            input_items.append(
                {
                    "type": "localImage",
                    "path": str(Path(image_path)),
                    "detail": "high",
                }
            )
        return input_items

    def _sandbox_policy(self, sandbox: str) -> dict[str, Any]:
        if sandbox == "read-only":
            return {"type": "readOnly", "networkAccess": False}
        if sandbox == "danger-full-access":
            return {"type": "dangerFullAccess"}
        return {"type": "workspaceWrite", "networkAccess": True}

    async def _request(self, method: str, params: dict[str, Any]) -> dict[str, Any]:
        request_id = self._next_id
        self._next_id += 1
        await self._write({"id": request_id, "method": method, "params": params})
        self._emit_progress({"method": method, "params": {"phase": "request_sent"}})

        while True:
            message = await self._read_message()
            self._emit_progress(message)
            if message.get("id") != request_id:
                continue
            if "error" in message:
                raise CodexAppServerError(str(message["error"]))
            result = message.get("result")
            return result if isinstance(result, dict) else {}

    def _emit_progress(self, message: dict[str, Any]) -> None:
        if self.progress_callback is None:
            return
        self.progress_callback(message)

    async def _notify(self, method: str, params: dict[str, Any]) -> None:
        await self._write({"method": method, "params": params})

    async def _write(self, message: dict[str, Any]) -> None:
        process = self._require_process()
        assert process.stdin is not None
        process.stdin.write((json.dumps(message, ensure_ascii=False) + "\n").encode("utf-8"))
        await process.stdin.drain()

    async def _read_message(self) -> dict[str, Any]:
        process = self._require_process()
        assert process.stdout is not None
        deadline = asyncio.get_running_loop().time() + self.timeout_seconds
        try:
            while True:
                if self.cancel_callback and self.cancel_callback():
                    raise CodexAppServerCancelled("Codex app-server request was stopped.")
                remaining = deadline - asyncio.get_running_loop().time()
                if remaining <= 0:
                    raise TimeoutError
                try:
                    line = await asyncio.wait_for(
                        process.stdout.readline(),
                        timeout=min(1, remaining),
                    )
                    break
                except TimeoutError:
                    continue
        except TimeoutError as exc:
            raise CodexAppServerError(
                f"Timed out waiting for Codex app-server. stderr={self.stderr_tail()}"
            ) from exc
        if not line:
            raise CodexAppServerError(
                f"Codex app-server exited unexpectedly. stderr={self.stderr_tail()}"
            )
        try:
            return json.loads(line.decode("utf-8"))
        except json.JSONDecodeError as exc:
            raise CodexAppServerError(
                f"Invalid Codex app-server JSON: {line!r}"
            ) from exc

    async def _read_stderr(self) -> None:
        process = self._require_process()
        assert process.stderr is not None
        while True:
            line = await process.stderr.readline()
            if not line:
                break
            self._stderr_parts.append(line.decode("utf-8", "replace"))
            self._stderr_parts = self._stderr_parts[-40:]

    def _require_process(self) -> asyncio.subprocess.Process:
        if self._process is None:
            raise CodexAppServerError("Codex app-server is not running.")
        return self._process

    def stderr_tail(self) -> str:
        return "".join(self._stderr_parts)[-4000:]

    def _extract_thread_id(self, response: dict[str, Any]) -> str | None:
        thread = response.get("thread")
        if isinstance(thread, dict) and isinstance(thread.get("id"), str):
            return thread["id"]
        thread_id = response.get("threadId")
        return thread_id if isinstance(thread_id, str) else None
