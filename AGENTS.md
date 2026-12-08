# AGENTS.md — vox2ai

Compact repo guide for coding sessions.

## Project shape

- **Single desktop frontend**: GNOME Shell extension in `gnome-extension/` talking over WebSocket (`ws://127.0.0.1:8765`) to a `systemd --user` Python backend.
- **Python backend**: `src/vox2ai/` (requires Python >= 3.11), CLI entry point `vox2ai` → `vox2ai.cli:cli`.
- **Unified agent**: `src/vox2ai/agent/loop.py` uses native OpenAI tool calling (`src/vox2ai/llm.py`) with 5 core tools (`run_command`, `read_file`, `write_file`, `clipboard`, `open_target`) and a real async approval gate (`request_approval`).
- **Minimal config**: `src/vox2ai/config.py` (`~/.config/vox2ai/config.toml`) is the single source of truth (`[llm]`, `[voice]`, `[safety]`, `[server]`). GSettings (`gnome-extension/schemas/org.gnome.shell.extensions.vox2ai.gschema.xml`) only stores GNOME UI/shortcut keys.

## Setup & Verification

```bash
pip install -e ".[dev]"
ruff check .
ruff format --check .
mypy src
pytest
```

- `ruff`: target `py311`, line length `100`, double quotes.
- `mypy`: `strict = true`, excludes `tests/`.
- `pytest`: `pythonpath = ["src"]`, `asyncio_mode = "auto"`.
- After editing the GNOME schema XML, run `glib-compile-schemas gnome-extension/schemas`.
- Never use deprecated `add_actor` in `gnome-extension/`; always use `add_child`.

## Safety model

- `src/vox2ai/commands.py` enforces `blocked_patterns` (always rejected) and `requires_approval` (`ask` vs `safe_only`).
- `AgentLoop` pauses on an `asyncio.Future` awaiting `approve_tool` / `deny_tool` before executing any tool requiring confirmation (`write_file`, unapproved `run_command`, `open_target` in `ask` mode).
