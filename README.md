# vox2ai

**vox2ai** is a simple, plug-and-play AI desktop agent integrated into GNOME/Linux.

Press **`Ctrl+Space`** (or click the panel dot) to speak or type — ask a question, attach a screenshot, or let it act on your PC using a small, safe set of native tools.

## Plug-and-Play Install

```bash
./install.sh
```

On GNOME Wayland, log out and back in once so GNOME Shell loads the extension.

### Zero-Config First Run
You don't need to edit config files to start:
- If `OPENAI_API_KEY` or `OPENROUTER_API_KEY` is set in your environment, vox2ai picks it up automatically.
- If **Ollama** is running locally (`localhost:11434`), vox2ai auto-detects your first model.
- Otherwise, click the panel dot and paste an API key (or choose Ollama) in the inline **Quick Setup** card.

## What It Does (Deliberately Minimal)

- **One unified assistant**: Q&A, follow-up chat, and PC actions in one flow (no modes to juggle).
- **Voice or text**: Press `Ctrl+Space` to speak with live waveform and silence auto-send, or type directly.
- **5 core PC tools** via native LLM tool calling:
  - `run_command` — shell commands (git, systemd, system checks, etc.) gated by safety rules
  - `read_file` / `write_file` — inspect or edit files (writes always ask for approval)
  - `clipboard` — read/write system clipboard (`wl-clipboard` / `xclip`)
  - `open_target` — open URLs, files, or folders (`xdg-open`)
- **Explicit safety**: Destructive commands are always blocked; mutating actions pause and show an inline **Approve / Deny** card before running.
- **Ask about screen**: Click the camera icon to attach a screenshot (uses vision if supported, falls back to `tesseract` OCR).

## Configuration

Single source of truth at `~/.config/vox2ai/config.toml` (editable via GNOME Preferences):

```toml
[llm]
provider = "openai"       # openai | openrouter | ollama | lmstudio | custom
model = "gpt-4.1-mini"
base_url = ""             # optional override for custom endpoints
api_key = ""              # or use OPENAI_API_KEY / OPENROUTER_API_KEY
supports_vision = true

[voice]
whisper_model = "small"
language = "auto"
input_device = ""         # empty = automatic
auto_finish = true

[safety]
command_approval = "ask"  # ask | safe_only
working_directory = "~"

[server]
host = "127.0.0.1"
port = 8765
```

## CLI

| Command | Description |
|---|---|
| `vox2ai` / `vox2ai server` | Run the local WebSocket backend |
| `vox2ai doctor` | Check provider, mic, screen capture, and tools |
| `vox2ai init` | Write a default `config.toml` |
| `vox2ai config-path` | Print config path |
| `vox2ai audio-devices` | List microphone input devices |

## Development

```bash
pip install -e ".[dev]"
ruff check .
ruff format --check .
mypy src
pytest
```
