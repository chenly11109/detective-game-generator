"""Tool registration for the top orchestrator."""

from tools.content_file_tool import build_content_file_tool
from tools.game_worker_tool import build_game_worker_tool


def build_orchestrator_tools(session_id: str, request_id: str | None = None):
    return [
        build_content_file_tool(),
        build_game_worker_tool(session_id, request_id=request_id),
    ]


__all__ = ["build_orchestrator_tools", "build_content_file_tool", "build_game_worker_tool"]
