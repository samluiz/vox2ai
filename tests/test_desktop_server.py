"""Tests for the slim DesktopController and WebSocket protocol."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import pytest

from vox2ai.config import AppConfig, load_config
from vox2ai.desktop_protocol import BackendEvent, parse_client_command
from vox2ai.desktop_server import DesktopController, ServerState
from vox2ai.llm import LLMResponse, ToolCall
from vox2ai.screen_context import CapturedScreen
from vox2ai.secrets import FallbackStore, set_secret_store


@pytest.fixture(autouse=True)
def _isolate_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    set_secret_store(FallbackStore())


def _make_controller(tmp_path: Path) -> tuple[DesktopController, list[dict[str, Any]]]:
    cfg = AppConfig()
    cfg.llm.api_key = "sk-test-1234567890"
    cfg.safety.working_directory = str(tmp_path)
    controller = DesktopController(cfg)
    events: list[dict[str, Any]] = []
    loop = asyncio.get_running_loop()
    controller.set_broadcast(lambda ev: events.append(ev.model_dump()), loop)
    return controller, events


def test_parse_client_command() -> None:
    cmd = parse_client_command('{"type": "submit_prompt", "text": "hello"}')
    assert cmd is not None
    assert cmd.type == "submit_prompt"
    assert parse_client_command("not json") is None
    assert parse_client_command('{"type": "unknown_cmd"}') is None


@pytest.mark.asyncio
async def test_submit_prompt_streams_answer_and_keeps_conversation(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    controller, events = _make_controller(tmp_path)
    seen_histories: list[list[dict[str, Any]]] = []

    def fake_chat(
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,  # noqa: ARG001
    ) -> LLMResponse:
        seen_histories.append(list(messages))
        return LLMResponse(content=f"Reply #{len(seen_histories)}")

    monkeypatch.setattr(controller._llm, "chat", fake_chat)

    await controller.handle_command(json.dumps({"type": "submit_prompt", "text": "First"}))
    assert controller._active_task is not None
    await controller._active_task

    done_events = [e for e in events if e["type"] == "answer_done"]
    assert len(done_events) == 1
    assert done_events[0]["text"] == "Reply #1"
    assert controller.state == ServerState.IDLE

    # Follow-up automatically includes turn 1 in history.
    await controller.handle_command(json.dumps({"type": "submit_prompt", "text": "Second"}))
    assert controller._active_task is not None
    await controller._active_task

    assert any(m.get("content") == "First" for m in seen_histories[1])
    assert any(m.get("content") == "Reply #1" for m in seen_histories[1])

    # Clearing resets conversation.
    await controller.handle_command(json.dumps({"type": "clear_conversation"}))
    assert controller._conversation.messages == []


@pytest.mark.asyncio
async def test_live_tool_approval_pause_and_approve(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    controller, events = _make_controller(tmp_path)
    responses = [
        LLMResponse(
            tool_calls=[
                ToolCall(id="tc1", name="run_command", arguments={"command": "echo hi"}),
            ]
        ),
        LLMResponse(content="Done: hi"),
    ]
    monkeypatch.setattr(controller._llm, "chat", lambda _m, _t=None: responses.pop(0))

    await controller.handle_command(json.dumps({"type": "submit_prompt", "text": "Say hi"}))

    # Wait until controller enters APPROVAL_REQUIRED.
    for _ in range(50):
        if controller.state == ServerState.APPROVAL_REQUIRED:
            break
        await asyncio.sleep(0.01)

    assert controller.state == ServerState.APPROVAL_REQUIRED
    approval_events = [e for e in events if e["type"] == "tool_approval_required"]
    assert len(approval_events) == 1
    assert approval_events[0]["command"] == "echo hi"

    await controller.handle_command(json.dumps({"type": "approve_tool"}))
    if controller._active_task is not None:
        await controller._active_task

    done = [e for e in events if e["type"] == "answer_done"]
    assert done[-1]["text"] == "Done: hi"
    assert controller.state == ServerState.IDLE


@pytest.mark.asyncio
async def test_cancel_while_waiting_for_approval(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    controller, _events = _make_controller(tmp_path)
    monkeypatch.setattr(
        controller._llm,
        "chat",
        lambda _m, _t=None: LLMResponse(
            tool_calls=[ToolCall(id="tc1", name="run_command", arguments={"command": "echo x"})]
        ),
    )

    await controller.handle_command(json.dumps({"type": "submit_prompt", "text": "Run"}))
    for _ in range(50):
        if controller.state == ServerState.APPROVAL_REQUIRED:
            break
        await asyncio.sleep(0.01)
    assert controller.state == ServerState.APPROVAL_REQUIRED

    await controller.handle_command(json.dumps({"type": "cancel"}))
    assert controller.state == ServerState.IDLE
    assert controller._approval_future is None


@pytest.mark.asyncio
async def test_capture_screen_and_vision_question_cleans_temp_file(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    controller, events = _make_controller(tmp_path)
    img = tmp_path / "shot.png"
    img.write_bytes(b"\x89PNG\r\n\x1a\n" + b"\x00" * 16)

    async def fake_capture() -> CapturedScreen:
        return CapturedScreen(
            image_path=img, mime_type="image/png", width=800, height=600, method="portal"
        )

    monkeypatch.setattr("vox2ai.desktop_server.capture_screen", fake_capture)
    monkeypatch.setattr(
        controller._llm,
        "complete_with_image",
        lambda _sys, _q, _p, _m="image/png": "I see a terminal window.",
    )

    await controller.handle_command(json.dumps({"type": "capture_screen"}))
    ready = [e for e in events if e["type"] == "screen_ready"]
    assert len(ready) == 1
    ctx_id = ready[0]["context_id"]

    await controller.handle_command(
        json.dumps(
            {
                "type": "submit_prompt",
                "text": "What is on screen?",
                "screen_context_id": ctx_id,
            }
        )
    )
    if controller._active_task is not None:
        await controller._active_task

    done = [e for e in events if e["type"] == "answer_done"]
    assert done[-1]["text"] == "I see a terminal window."
    assert not img.exists()


@pytest.mark.asyncio
async def test_update_settings_persists_to_config(tmp_path: Path) -> None:
    controller, events = _make_controller(tmp_path)
    await controller.handle_command(
        json.dumps(
            {
                "type": "update_settings",
                "patch": {
                    "llm": {"provider": "ollama", "model": "llama3.2"},
                    "safety": {"command_approval": "safe_only"},
                },
            }
        )
    )

    saved = load_config(auto_detect=False)
    assert saved.llm.provider == "ollama"
    assert saved.llm.model == "llama3.2"
    assert saved.safety.command_approval == "safe_only"
    assert any(e["type"] == "settings" for e in events)
    assert isinstance(BackendEvent, object)
