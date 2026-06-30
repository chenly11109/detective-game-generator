"""Manual behavior smoke test for the top orchestrator."""

from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from agents import Runner

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from agent.orchestrator import build_top_orchestrator
from agent.session_store import create_cli_session, record_session_activity


def tool_calls(result: Any) -> list[str]:
    names: list[str] = []
    for item in getattr(result, "new_items", []):
        raw = getattr(item, "raw_item", None)
        name = getattr(raw, "name", None)
        if name:
            names.append(str(name))
    return names


async def run_case(session_id: str, message: str) -> tuple[str, list[str]]:
    agent = build_top_orchestrator(session_id=session_id)
    session = create_cli_session(session_id)
    record_session_activity(session_id, message)
    result = await Runner.run(agent, message, session=session)
    return str(result.final_output), tool_calls(result)


async def main() -> None:
    load_dotenv()
    parser = argparse.ArgumentParser()
    parser.add_argument("--cwd", required=True)
    args = parser.parse_args()

    cwd = str(Path(args.cwd).resolve())
    cases = [
        (
            "design_only",
            "请为一个最小文字侦探游戏做设计。不要写文件，不要调用 worker，只给出简短设计。",
        ),
        (
            "content_json",
            f"已确认。请把刚才这个最小游戏设计保存为 JSON，cwd={cwd}，路径 game_design.json。这个是游戏内容文件，不要调用 game_worker。",
        ),
        (
            "python_script",
            f"已确认。请在 cwd={cwd} 写一个 Python 脚本 scripts/validate_game_design.py，用来读取 game_design.json 并检查 title 和 core_loop 字段。这是代码脚本任务。",
        ),
    ]

    for name, message in cases:
        print(f"=== {name} ===")
        output, calls = await run_case("behavior_smoke", message)
        print("tools:", calls)
        print("output:", output[:1200].replace("\n", " "))


if __name__ == "__main__":
    asyncio.run(main())
