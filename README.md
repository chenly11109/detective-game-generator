# GameDevAgent

Minimal CLI-first game generation agent.

Current MVP:

- Top Orchestrator is the main creative and production brain.
- `content_file` lets the Top Orchestrator read/write non-code game content files.
- `game_worker` uses Codex app-server only for Python/code script work or image generation.
- CLI image input supports PNG/JPEG/WebP/GIF local paths.
- User-defined `.md`/`.txt` skills and memory are loaded from `userData/skills` and `userData/memory`.
- UI is intentionally not included yet.

Run:

```powershell
python cli.py
```

With images:

```powershell
python cli.py --image .\reference.png
```

CLI commands:

```text
/sessions
/messages
/progress
/delete <session_id>
/exit
```
