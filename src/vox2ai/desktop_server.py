"""Local WebSocket backend controller for vox2ai."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time
import uuid
from collections.abc import Callable
from enum import StrEnum
from pathlib import Path
from typing import Any

import websockets

from vox2ai.agent import AgentLoop, ApprovalRequest, build_default_registry
from vox2ai.audio_input import list_input_devices
from vox2ai.audio_test import AudioInputTestSession
from vox2ai.commands import classify_command_risk, is_blocked, run_command
from vox2ai.config import AppConfig, LLMConfig, load_config, save_config
from vox2ai.conversation import ConversationMemory
from vox2ai.desktop_protocol import (
    AnswerDeltaEvent,
    AnswerDoneEvent,
    AnswerStartEvent,
    ApproveToolCommand,
    AudioLevelEvent,
    AudioTestLevelEvent,
    BackendEvent,
    CancelCommand,
    CaptureScreenCommand,
    ClearConversationCommand,
    ConversationClearedEvent,
    DenyToolCommand,
    ErrorEvent,
    GetSettingsCommand,
    ProviderTestResultEvent,
    RunCommandDirectCommand,
    ScreenReadyEvent,
    SettingsEvent,
    StartAudioTestCommand,
    StartRecordingCommand,
    StateEvent,
    StopAudioTestCommand,
    StopRecordingCommand,
    SubmitPromptCommand,
    TestProviderCommand,
    ToolApprovalRequiredEvent,
    ToolFinishedEvent,
    ToolStartedEvent,
    TranscriptEvent,
    UpdateSettingsCommand,
    parse_client_command,
    serialize_event,
)
from vox2ai.errors import Vox2AIError
from vox2ai.llm import LLMClient
from vox2ai.providers import test_provider_connection
from vox2ai.recorder import AudioLevel, StreamingRecorder
from vox2ai.screen_context import (
    CapturedScreen,
    capture_screen,
    ocr_available,
    ocr_screen,
    screen_capture_available,
)
from vox2ai.secrets import get_secret_store
from vox2ai.settings import needs_setup, sanitize_config
from vox2ai.stt import transcribe_audio

log = logging.getLogger("vox2ai")


class ServerState(StrEnum):
    IDLE = "idle"
    LISTENING = "listening"
    TRANSCRIBING = "transcribing"
    THINKING = "thinking"
    ANSWERING = "answering"
    APPROVAL_REQUIRED = "approval_required"
    ERROR = "error"


class DesktopController:
    """Single-flow controller connecting voice, screen, and the unified PC agent."""

    def __init__(self, config: AppConfig) -> None:
        self._config = config
        self._state = ServerState.IDLE
        self._conversation = ConversationMemory(max_turns=10)
        self._llm = LLMClient(config.llm)
        self._tools = build_default_registry(config.safety)

        self._broadcast: Callable[[BackendEvent], None] | None = None
        self._loop: asyncio.AbstractEventLoop | None = None

        self._generation = 0
        self._active_task: asyncio.Task[None] | None = None
        self._active_agent: AgentLoop | None = None
        self._approval_future: asyncio.Future[bool] | None = None

        self._recorder: StreamingRecorder | None = None
        self._recording_started_at = 0.0
        self._last_speech_at = 0.0
        self._speech_detected = False
        self._auto_stop_pending = False

        self._audio_test: AudioInputTestSession | None = None
        self._screens: dict[str, CapturedScreen] = {}

    @property
    def state(self) -> ServerState:
        return self._state

    @property
    def config(self) -> AppConfig:
        return self._config

    def set_broadcast(
        self,
        fn: Callable[[BackendEvent], None],
        loop: asyncio.AbstractEventLoop,
    ) -> None:
        self._broadcast = fn
        self._loop = loop

    def _send(self, event: BackendEvent) -> None:
        if self._broadcast is not None:
            self._broadcast(event)

    def _send_threadsafe(self, event: BackendEvent) -> None:
        if self._loop is not None and self._broadcast is not None:
            self._loop.call_soon_threadsafe(self._broadcast, event)

    def _set_state(self, state: ServerState, message: str = "") -> None:
        self._state = state
        self._send(StateEvent(state=state.value, message=message))

    def _settings_event(self) -> SettingsEvent:
        try:
            devices = list_input_devices()
        except Exception:
            devices = []
        return SettingsEvent(
            config=sanitize_config(self._config),
            audio_devices=devices,
            capabilities={
                "voice": bool(devices),
                "screen": screen_capture_available(),
                "ocr": ocr_available(),
            },
        )

    def _rebuild_clients(self) -> None:
        self._llm = LLMClient(self._config.llm)
        self._tools = build_default_registry(self._config.safety)

    # ── Command dispatch ──────────────────────────────────────

    async def handle_command(self, raw: str) -> None:
        cmd = parse_client_command(raw)
        if cmd is None:
            self._send(ErrorEvent(message="Invalid command payload."))
            return

        if isinstance(cmd, SubmitPromptCommand):
            await self._handle_submit_prompt(cmd.text, cmd.screen_context_id)
        elif isinstance(cmd, StartRecordingCommand):
            await self._handle_start_recording()
        elif isinstance(cmd, StopRecordingCommand):
            await self._handle_stop_recording()
        elif isinstance(cmd, CancelCommand):
            await self._handle_cancel()
        elif isinstance(cmd, ClearConversationCommand):
            self._conversation.clear()
            self._clear_screens()
            self._send(ConversationClearedEvent())
        elif isinstance(cmd, ApproveToolCommand):
            self._resolve_approval(True)
        elif isinstance(cmd, DenyToolCommand):
            self._resolve_approval(False)
        elif isinstance(cmd, RunCommandDirectCommand):
            await self._handle_run_command_direct(cmd.command)
        elif isinstance(cmd, CaptureScreenCommand):
            await self._handle_capture_screen()
        elif isinstance(cmd, GetSettingsCommand):
            self._send(self._settings_event())
        elif isinstance(cmd, UpdateSettingsCommand):
            self._handle_update_settings(cmd.patch)
        elif isinstance(cmd, TestProviderCommand):
            await self._handle_test_provider(cmd.llm)
        elif isinstance(cmd, StartAudioTestCommand):
            self._handle_start_audio_test(cmd.device)
        elif isinstance(cmd, StopAudioTestCommand):
            self._stop_audio_test()

    # ── Voice recording ───────────────────────────────────────

    async def _handle_start_recording(self) -> None:
        if self._state in (
            ServerState.LISTENING,
            ServerState.TRANSCRIBING,
            ServerState.THINKING,
            ServerState.ANSWERING,
            ServerState.APPROVAL_REQUIRED,
        ):
            return

        self._stop_audio_test()
        self._generation += 1
        generation = self._generation
        self._recording_started_at = time.monotonic()
        self._last_speech_at = self._recording_started_at
        self._speech_detected = False
        self._auto_stop_pending = False

        recorder = StreamingRecorder(
            sample_rate=self._config.voice.sample_rate,
            min_duration_seconds=self._config.voice.min_duration_seconds,
            min_rms=self._config.voice.min_rms,
            input_device=self._config.voice.input_device,
            on_audio_level=lambda lvl: self._on_audio_level(lvl, generation),
        )
        try:
            recorder.start()
        except Vox2AIError as exc:
            self._send(ErrorEvent(message=str(exc)))
            self._set_state(ServerState.IDLE)
            return

        self._recorder = recorder
        self._set_state(ServerState.LISTENING, "Listening...")

    def _on_audio_level(self, level: AudioLevel, generation: int) -> None:
        if generation != self._generation or self._state != ServerState.LISTENING:
            return
        now = time.monotonic()
        speaking = level.rms >= self._config.voice.voice_activity_threshold
        if speaking:
            self._speech_detected = True
            self._last_speech_at = now

        self._send_threadsafe(AudioLevelEvent(rms=level.rms, peak=level.peak, speaking=speaking))

        if not self._config.voice.auto_finish or self._auto_stop_pending:
            return

        elapsed_ms = (now - self._recording_started_at) * 1000
        silence_ms = (now - self._last_speech_at) * 1000
        if (
            self._speech_detected
            and elapsed_ms >= 700
            and silence_ms >= self._config.voice.silence_timeout_ms
        ) or elapsed_ms >= 60000:
            self._auto_stop_pending = True
            if self._loop is not None:
                self._loop.call_soon_threadsafe(
                    lambda: asyncio.create_task(self._finish_recording(generation))
                )

    async def _handle_stop_recording(self) -> None:
        if self._state != ServerState.LISTENING:
            return
        await self._finish_recording(self._generation)

    async def _finish_recording(self, generation: int) -> None:
        if generation != self._generation or self._recorder is None:
            return
        recorder = self._recorder
        self._recorder = None
        self._set_state(ServerState.TRANSCRIBING, "Transcribing...")

        try:
            recorded = await asyncio.to_thread(recorder.stop)
        except Vox2AIError as exc:
            if generation == self._generation:
                self._send(ErrorEvent(message=str(exc)))
                self._set_state(ServerState.IDLE)
            return

        try:
            result = await asyncio.to_thread(
                transcribe_audio,
                recorded.path,
                self._config.voice.whisper_model,
                self._config.voice.language,
            )
        except Vox2AIError as exc:
            if generation == self._generation:
                self._send(ErrorEvent(message=str(exc)))
                self._set_state(ServerState.IDLE)
            return
        finally:
            with contextlib.suppress(OSError):
                recorded.path.unlink()

        if generation != self._generation:
            return

        text = result.raw_text.strip()
        self._send(TranscriptEvent(text=text))
        await self._start_prompt_task(text, screen_context_id=None)

    # ── Unified Prompt & Agent Execution ──────────────────────

    async def _handle_submit_prompt(
        self,
        text: str,
        screen_context_id: str | None = None,
    ) -> None:
        cleaned = text.strip()
        if not cleaned:
            self._send(ErrorEvent(message="Empty prompt."))
            return
        if self._state in (
            ServerState.THINKING,
            ServerState.ANSWERING,
            ServerState.APPROVAL_REQUIRED,
        ):
            self._send(ErrorEvent(message="Busy — wait or cancel the current request."))
            return
        await self._start_prompt_task(cleaned, screen_context_id=screen_context_id)

    async def _start_prompt_task(
        self,
        prompt: str,
        screen_context_id: str | None,
    ) -> None:
        if needs_setup(self._config):
            self._send(ErrorEvent(message="Configure an AI provider or start local Ollama first."))
            self._send(self._settings_event())
            self._set_state(ServerState.IDLE)
            return

        self._generation += 1
        generation = self._generation
        self._set_state(ServerState.THINKING, "Thinking...")
        self._active_task = asyncio.create_task(
            self._run_prompt(prompt, screen_context_id, generation)
        )

    async def _run_prompt(
        self,
        prompt: str,
        screen_context_id: str | None,
        generation: int,
    ) -> None:
        screen = self._screens.pop(screen_context_id, None) if screen_context_id else None
        try:
            history = self._conversation.as_chat_messages()
            if screen is not None:
                answer = await self._answer_with_screen(prompt, screen, history, generation)
            else:
                answer = await self._run_agent(prompt, history, generation)

            if generation != self._generation:
                return

            self._conversation.append("user", prompt)
            self._conversation.append("assistant", answer)
            await self._stream_answer(answer, generation)
        except asyncio.CancelledError:
            return
        except Vox2AIError as exc:
            if generation == self._generation:
                self._send(ErrorEvent(message=str(exc)))
                self._set_state(ServerState.IDLE)
        except Exception as exc:
            log.exception("Unexpected agent error")
            if generation == self._generation:
                self._send(ErrorEvent(message=f"Internal error: {exc}"))
                self._set_state(ServerState.IDLE)
        finally:
            if screen is not None:
                with contextlib.suppress(OSError):
                    screen.image_path.unlink()
            if generation == self._generation:
                self._active_agent = None
                self._active_task = None

    async def _run_agent(
        self,
        prompt: str,
        history: list[dict[str, str]],
        generation: int,
    ) -> str:
        agent = AgentLoop(
            llm_client=self._llm,
            tool_registry=self._tools,
            safety=self._config.safety,
            on_tool_start=lambda tool, summary: self._send(
                ToolStartedEvent(tool=tool, summary=summary)
            ),
            on_tool_finish=lambda tool, ok, summary, out: self._send(
                ToolFinishedEvent(tool=tool, success=ok, summary=summary, output=out)
            ),
            request_approval=lambda req: self._await_user_approval(req, generation),
        )
        self._active_agent = agent
        return await agent.run(prompt, history=history)

    async def _answer_with_screen(
        self,
        question: str,
        screen: CapturedScreen,
        history: list[dict[str, str]],
        generation: int,
    ) -> str:
        if self._config.llm.supports_vision:
            try:
                return await asyncio.to_thread(
                    self._llm.complete_with_image,
                    (
                        "You are vox2ai, a concise Linux desktop assistant. "
                        "Answer the user's question about the attached screenshot."
                    ),
                    question,
                    screen.image_path,
                    screen.mime_type,
                )
            except Vox2AIError as exc:
                if not ocr_available():
                    raise
                log.info("Vision call failed (%s); falling back to OCR", exc)

        ocr_text = await asyncio.to_thread(
            ocr_screen, screen.image_path, self._config.voice.language
        )
        if isinstance(ocr_text, Vox2AIError):
            raise ocr_text
        combined = f"Screen OCR text:\n{ocr_text}\n\nQuestion: {question}"
        return await self._run_agent(combined, history, generation)

    async def _await_user_approval(
        self,
        req: ApprovalRequest,
        generation: int,
    ) -> bool:
        if generation != self._generation:
            return False

        loop = asyncio.get_running_loop()
        future: asyncio.Future[bool] = loop.create_future()
        self._approval_future = future

        self._set_state(ServerState.APPROVAL_REQUIRED, "Approval required")
        self._send(
            ToolApprovalRequiredEvent(
                tool=req.tool,
                summary=req.summary,
                command=req.command,
                risk=req.risk,
                detail=req.detail,
                blocked=False,
            )
        )
        try:
            approved = await future
        finally:
            if self._approval_future is future:
                self._approval_future = None

        if generation == self._generation:
            self._set_state(ServerState.THINKING, "Running..." if approved else "Thinking...")
        return approved

    def _resolve_approval(self, approved: bool) -> None:
        if self._approval_future is not None and not self._approval_future.done():
            self._approval_future.set_result(approved)

    async def _handle_run_command_direct(self, command: str) -> None:
        """Run a shell command clicked from a Markdown code card, using the same approval gate."""
        cmd = command.strip()
        if not cmd:
            return
        if is_blocked(cmd, self._config.safety):
            self._send(
                ToolApprovalRequiredEvent(
                    tool="run_command",
                    summary=cmd,
                    command=cmd,
                    risk="high",
                    detail="Blocked by safety policy.",
                    blocked=True,
                )
            )
            return

        self._generation += 1
        generation = self._generation
        self._active_task = asyncio.create_task(self._run_direct_command_task(cmd, generation))

    async def _run_direct_command_task(self, cmd: str, generation: int) -> None:
        try:
            req = ApprovalRequest(
                tool="run_command",
                summary=cmd,
                command=cmd,
                risk=classify_command_risk(cmd),
                detail=f"Working directory: {self._config.safety.working_directory}",
            )
            approved = await self._await_user_approval(req, generation)
            if not approved or generation != self._generation:
                if generation == self._generation:
                    self._set_state(ServerState.IDLE)
                return

            self._send(ToolStartedEvent(tool="run_command", summary=cmd))
            cwd = Path(self._config.safety.working_directory).expanduser()
            if not cwd.exists():
                cwd = Path.home()
            result = await asyncio.to_thread(
                run_command,
                cmd,
                cwd,
                self._config.safety.timeout_seconds,
                self._config.safety.max_output_chars,
            )
            out = result.stdout.strip() or result.stderr.strip() or f"Exited {result.exit_code}"
            self._send(
                ToolFinishedEvent(
                    tool="run_command",
                    success=result.exit_code == 0 and not result.timed_out,
                    summary=cmd,
                    output=out[:2000],
                )
            )
            self._set_state(ServerState.IDLE)
        except asyncio.CancelledError:
            return
        except Exception as exc:
            if generation == self._generation:
                self._send(ErrorEvent(message=str(exc)))
                self._set_state(ServerState.IDLE)
        finally:
            if generation == self._generation:
                self._active_task = None

    async def _stream_answer(self, text: str, generation: int) -> None:
        if generation != self._generation:
            return
        self._set_state(ServerState.ANSWERING, "")
        self._send(AnswerStartEvent())
        chunk_size = 48
        for idx in range(0, len(text), chunk_size):
            if generation != self._generation:
                return
            self._send(AnswerDeltaEvent(delta=text[idx : idx + chunk_size]))
            await asyncio.sleep(0)
        if generation != self._generation:
            return
        self._send(AnswerDoneEvent(text=text))
        self._set_state(ServerState.IDLE)

    # ── Cancellation ──────────────────────────────────────────

    async def _handle_cancel(self) -> None:
        self._generation += 1
        if self._recorder is not None:
            self._recorder.cancel()
            self._recorder = None
        if self._active_agent is not None:
            self._active_agent.cancel()
            self._active_agent = None
        if self._approval_future is not None and not self._approval_future.done():
            self._approval_future.set_result(False)
            self._approval_future = None
        if self._active_task is not None and not self._active_task.done():
            self._active_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._active_task
            self._active_task = None
        self._set_state(ServerState.IDLE)

    # ── Screen capture ────────────────────────────────────────

    async def _handle_capture_screen(self) -> None:
        result = await capture_screen()
        if isinstance(result, Vox2AIError):
            self._send(ErrorEvent(message=str(result)))
            return
        context_id = uuid.uuid4().hex[:12]
        self._screens[context_id] = result
        self._send(
            ScreenReadyEvent(
                context_id=context_id,
                image_path=str(result.image_path),
                width=result.width,
                height=result.height,
            )
        )

    def _clear_screens(self) -> None:
        for captured in self._screens.values():
            with contextlib.suppress(OSError):
                captured.image_path.unlink()
        self._screens.clear()

    # ── Settings & Audio Test ─────────────────────────────────

    def _handle_update_settings(self, patch: dict[str, Any]) -> None:
        try:
            updated = apply_settings_patch(self._config, patch)
            save_config(updated)
        except Exception as exc:
            self._send(ErrorEvent(message=f"Invalid settings: {exc}"))
            return

        self._config = updated
        self._rebuild_clients()
        self._send(self._settings_event())

    async def _handle_test_provider(self, llm_override: dict[str, Any] | None) -> None:
        test_cfg = self._config.llm.model_copy()
        if llm_override:
            for field in ("provider", "model", "base_url", "api_key"):
                if field in llm_override and llm_override[field] is not None:
                    val = str(llm_override[field]).strip()
                    if field == "api_key" and not val:
                        continue
                    setattr(test_cfg, field, val)
        ok, message = await asyncio.to_thread(test_provider_connection, test_cfg)
        self._send(ProviderTestResultEvent(ok=ok, message=message))

    def _handle_start_audio_test(self, device: str | None) -> None:
        self._stop_audio_test()
        voice = self._config.voice.model_copy()
        if device is not None:
            voice.input_device = device.strip()
        session = AudioInputTestSession(
            voice,
            callback=lambda data: self._send_threadsafe(
                AudioTestLevelEvent(
                    rms=float(data["rms"]),
                    peak=float(data["peak"]),
                    speech_detected=bool(data["speech_detected"]),
                )
            ),
        )
        try:
            session.start()
        except Vox2AIError as exc:
            self._send(ErrorEvent(message=str(exc)))
            return
        self._audio_test = session

    def _stop_audio_test(self) -> None:
        if self._audio_test is not None:
            self._audio_test.stop()
            self._audio_test = None


def apply_settings_patch(config: AppConfig, patch: dict[str, Any]) -> AppConfig:
    """Validate and merge a partial settings dict onto *config*."""
    data = config.model_dump(mode="python")

    llm_patch = patch.get("llm")
    if isinstance(llm_patch, dict):
        llm_data = dict(data["llm"])
        for key in ("provider", "model", "base_url", "supports_vision", "timeout_seconds"):
            if key in llm_patch and llm_patch[key] is not None:
                llm_data[key] = llm_patch[key]
        if "api_key" in llm_patch:
            raw_key = str(llm_patch["api_key"] or "").strip()
            if raw_key:
                llm_data["api_key"] = raw_key
                with contextlib.suppress(Exception):
                    get_secret_store().save("api_key", raw_key)
        data["llm"] = llm_data

    voice_patch = patch.get("voice")
    if isinstance(voice_patch, dict):
        voice_data = dict(data["voice"])
        for key in (
            "whisper_model",
            "language",
            "input_device",
            "auto_finish",
            "silence_timeout_ms",
            "voice_activity_threshold",
        ):
            if key in voice_patch and voice_patch[key] is not None:
                voice_data[key] = voice_patch[key]
        data["voice"] = voice_data

    safety_patch = patch.get("safety")
    if isinstance(safety_patch, dict):
        safety_data = dict(data["safety"])
        for key in ("command_approval", "working_directory", "timeout_seconds"):
            if key in safety_patch and safety_patch[key] is not None:
                safety_data[key] = safety_patch[key]
        data["safety"] = safety_data

    return AppConfig.model_validate(data)


class DesktopServer:
    """WebSocket server hosting a single shared DesktopController."""

    def __init__(self, config: AppConfig) -> None:
        self._config = config
        self._controller = DesktopController(config)
        self._clients: set[Any] = set()
        self._server: Any = None

    @property
    def controller(self) -> DesktopController:
        return self._controller

    async def start(self) -> None:
        loop = asyncio.get_running_loop()
        self._controller.set_broadcast(self._broadcast, loop)
        self._server = await websockets.serve(
            self._handle_client,
            self._config.server.host,
            self._config.server.port,
        )
        log.info(
            "vox2ai server listening on ws://%s:%d",
            self._config.server.host,
            self._config.server.port,
        )

    async def stop(self) -> None:
        await self._controller._handle_cancel()
        self._controller._stop_audio_test()
        self._controller._clear_screens()
        if self._server is not None:
            self._server.close()
            await self._server.wait_closed()

    def _broadcast(self, event: BackendEvent) -> None:
        payload = serialize_event(event)
        for ws in list(self._clients):
            asyncio.create_task(self._safe_send(ws, payload))

    async def _safe_send(self, ws: Any, payload: str) -> None:
        try:
            await ws.send(payload)
        except Exception:
            self._clients.discard(ws)

    async def _handle_client(self, websocket: Any) -> None:
        self._clients.add(websocket)
        try:
            await websocket.send(serialize_event(StateEvent(state=self._controller.state.value)))
            await websocket.send(serialize_event(self._controller._settings_event()))
            async for message in websocket:
                if isinstance(message, str):
                    await self._controller.handle_command(message)
        except websockets.ConnectionClosed:
            pass
        finally:
            self._clients.discard(websocket)


def run_server(host: str | None = None, port: int | None = None) -> None:
    """Start the local WebSocket server (blocking)."""
    logging.basicConfig(level=logging.INFO, format="[vox2ai] %(levelname)s: %(message)s")
    config = load_config(auto_detect=True, probe_local=True)
    if host:
        config.server.host = host
    if port is not None:
        config.server.port = port

    async def _run() -> None:
        server = DesktopServer(config)
        await server.start()
        try:
            await asyncio.Future()
        finally:
            await server.stop()

    with contextlib.suppress(KeyboardInterrupt):
        asyncio.run(_run())


__all__ = [
    "DesktopController",
    "DesktopServer",
    "LLMConfig",
    "ServerState",
    "apply_settings_patch",
    "run_server",
]
