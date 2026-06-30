"""Manual connection smoke tests."""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

from agents import Runner

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from agent.orchestrator import build_top_orchestrator
from agent.session_store import create_cli_session
from tools.game_worker_tool import build_game_worker_tool


async def test_top() -> None:
    session_id = "connection_smoke_top"
    agent = build_top_orchestrator(session_id=session_id)
    session = create_cli_session(session_id)
    result = await Runner.run(
        agent,
        "连接测试：请只回复 ok，不要调用工具。",
        session=session,
    )
    print(result.final_output)


async def test_worker(cwd: str) -> None:
    tool = build_game_worker_tool("connection_smoke_worker")
    payload = {
        "prompt": "Connection smoke test. Do not edit files. Reply only: ok.",
        "cwd": cwd,
        "sandbox": "read-only",
        "approval_policy": "never",
        "allow_agent_workspace": True,
        "force_new_thread": True,
    }
    result = await tool.on_invoke_tool(None, json.dumps(payload, ensure_ascii=False))
    data = json.loads(result)
    if data.get("ok"):
        print(data.get("final_response", ""))
    else:
        print(json.dumps(data, ensure_ascii=False))


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--top", action="store_true")
    parser.add_argument("--worker", action="store_true")
    parser.add_argument("--cwd", default=".")
    args = parser.parse_args()

    if args.top:
        await test_top()
    if args.worker:
        await test_worker(args.cwd)


if __name__ == "__main__":
    asyncio.run(main())
