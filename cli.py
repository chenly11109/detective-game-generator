"""Minimal CLI for GameDevAgent."""

from __future__ import annotations

import argparse
import asyncio
import base64
import mimetypes
from pathlib import Path
import sys
import uuid
from typing import Any

from dotenv import load_dotenv
from agents import Runner

from agent.orchestrator import build_top_orchestrator
from agent.session_store import (
    create_cli_session,
    delete_session,
    list_display_messages,
    list_session_summaries,
    record_session_activity,
    scrub_session_image_data_urls,
)
from app.request_cancellation import finish_request, start_request
from tools.worker_progress import get_worker_progress


MAX_IMAGE_COUNT = 4
MAX_IMAGE_BYTES = 8 * 1024 * 1024
SUPPORTED_IMAGE_MEDIA_TYPES = {
    "image/png",
    "image/jpeg",
    "image/webp",
    "image/gif",
}


def image_path_to_input(path_text: str) -> dict[str, Any]:
    path = Path(path_text).expanduser().resolve()
    if not path.is_file():
        raise ValueError(f"Image path does not exist: {path}")

    media_type = mimetypes.guess_type(path.name)[0] or ""
    if media_type not in SUPPORTED_IMAGE_MEDIA_TYPES:
        raise ValueError(f"Unsupported image type: {path}")

    content = path.read_bytes()
    if not content:
        raise ValueError(f"Image is empty: {path}")
    if len(content) > MAX_IMAGE_BYTES:
        raise ValueError(f"Image is too large: {path}")

    encoded = base64.b64encode(content).decode("ascii")
    return {
        "type": "input_image",
        "image_url": f"data:{media_type};base64,{encoded}",
        "detail": "auto",
    }


def build_cli_input(message: str, image_inputs: list[dict[str, Any]]) -> Any:
    if not image_inputs:
        return message
    return [
        {
            "role": "user",
            "content": [
                {"type": "input_text", "text": message},
                *image_inputs,
            ],
        }
    ]


async def run_agent_message(
    *,
    session_id: str,
    session: Any,
    message: str,
    image_inputs: list[dict[str, Any]],
) -> None:
    record_session_activity(session_id, message)
    active_request = start_request(session_id)
    agent = build_top_orchestrator(
        session_id=session_id,
        request_id=active_request.request_id,
    )
    try:
        result = await Runner.run(
            agent,
            build_cli_input(message, image_inputs),
            session=session,
        )
        print(f"\nTop> {result.final_output}")
    finally:
        finish_request(session_id, active_request.request_id)
        if image_inputs:
            scrub_session_image_data_urls(session_id)


async def run_cli(session_id: str, image_paths: list[str], once: str | None) -> None:
    session = create_cli_session(session_id)
    if len(image_paths) > MAX_IMAGE_COUNT:
        raise ValueError(f"Too many images. Max count is {MAX_IMAGE_COUNT}.")
    image_inputs = [image_path_to_input(path) for path in image_paths]

    print(f"GameDevAgent CLI session: {session_id}")
    if image_inputs:
        print(f"Loaded {len(image_inputs)} image(s).")
    if once:
        await run_agent_message(
            session_id=session_id,
            session=session,
            message=once,
            image_inputs=image_inputs,
        )
        return
    print("Commands: /exit, /sessions, /messages, /progress")

    while True:
        try:
            message = input("\nYou> ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return
        if not message:
            continue
        if message in {"/exit", "/quit"}:
            return
        if message == "/sessions":
            for summary in list_session_summaries():
                print(f"{summary.session_id} | {summary.message_count} | {summary.title}")
            continue
        if message == "/messages":
            for item in list_display_messages(session_id):
                print(f"{item.role}> {item.text}")
            continue
        if message.startswith("/delete "):
            target = message.split(" ", 1)[1].strip()
            delete_session(target)
            print(f"Deleted session: {target}")
            continue
        if message == "/progress":
            progress = get_worker_progress(session_id)
            print(progress.model_dump() if progress else "No worker progress.")
            continue

        await run_agent_message(
            session_id=session_id,
            session=session,
            message=message,
            image_inputs=image_inputs,
        )


def main() -> None:
    load_dotenv()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="Run the GameDevAgent CLI.")
    parser.add_argument("--session-id", default=f"session_{uuid.uuid4().hex}")
    parser.add_argument(
        "--image",
        action="append",
        default=[],
        help="Attach a local image path to each CLI message. Can be repeated.",
    )
    parser.add_argument("--once", help="Send one message and exit.")
    args = parser.parse_args()
    asyncio.run(run_cli(args.session_id, args.image, args.once))


if __name__ == "__main__":
    main()
