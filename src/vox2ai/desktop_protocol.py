"""Minimal typed WebSocket protocol between the GNOME extension and backend."""

from __future__ import annotations

import json
from typing import Any, Literal

from pydantic import BaseModel, Field

# ── Client → Backend commands ─────────────────────────────────


class SubmitPromptCommand(BaseModel):
    type: Literal["submit_prompt"] = "submit_prompt"
    text: str
    screen_context_id: str | None = None


class StartRecordingCommand(BaseModel):
    type: Literal["start_recording"] = "start_recording"


class StopRecordingCommand(BaseModel):
    type: Literal["stop_recording"] = "stop_recording"


class CancelCommand(BaseModel):
    type: Literal["cancel"] = "cancel"


class ClearConversationCommand(BaseModel):
    type: Literal["clear_conversation"] = "clear_conversation"


class ApproveToolCommand(BaseModel):
    type: Literal["approve_tool"] = "approve_tool"


class DenyToolCommand(BaseModel):
    type: Literal["deny_tool"] = "deny_tool"


class RunCommandDirectCommand(BaseModel):
    type: Literal["run_command_direct"] = "run_command_direct"
    command: str


class CaptureScreenCommand(BaseModel):
    type: Literal["capture_screen"] = "capture_screen"


class GetSettingsCommand(BaseModel):
    type: Literal["get_settings"] = "get_settings"


class UpdateSettingsCommand(BaseModel):
    type: Literal["update_settings"] = "update_settings"
    patch: dict[str, Any] = Field(default_factory=dict)


class TestProviderCommand(BaseModel):
    type: Literal["test_provider"] = "test_provider"
    llm: dict[str, Any] | None = None


class StartAudioTestCommand(BaseModel):
    type: Literal["start_audio_test"] = "start_audio_test"
    device: str | None = None


class StopAudioTestCommand(BaseModel):
    type: Literal["stop_audio_test"] = "stop_audio_test"


ClientCommand = (
    SubmitPromptCommand
    | StartRecordingCommand
    | StopRecordingCommand
    | CancelCommand
    | ClearConversationCommand
    | ApproveToolCommand
    | DenyToolCommand
    | RunCommandDirectCommand
    | CaptureScreenCommand
    | GetSettingsCommand
    | UpdateSettingsCommand
    | TestProviderCommand
    | StartAudioTestCommand
    | StopAudioTestCommand
)

_COMMAND_MAP: dict[str, type[BaseModel]] = {
    "submit_prompt": SubmitPromptCommand,
    "start_recording": StartRecordingCommand,
    "stop_recording": StopRecordingCommand,
    "cancel": CancelCommand,
    "clear_conversation": ClearConversationCommand,
    "approve_tool": ApproveToolCommand,
    "deny_tool": DenyToolCommand,
    "run_command_direct": RunCommandDirectCommand,
    "capture_screen": CaptureScreenCommand,
    "get_settings": GetSettingsCommand,
    "update_settings": UpdateSettingsCommand,
    "test_provider": TestProviderCommand,
    "start_audio_test": StartAudioTestCommand,
    "stop_audio_test": StopAudioTestCommand,
}


def parse_client_command(raw: str) -> ClientCommand | None:
    """Parse a JSON WebSocket message into a typed ClientCommand, or None if invalid."""
    try:
        data = json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        return None
    if not isinstance(data, dict):
        return None
    cmd_type = data.get("type")
    if not isinstance(cmd_type, str):
        return None
    model_cls = _COMMAND_MAP.get(cmd_type)
    if model_cls is None:
        return None
    try:
        return model_cls.model_validate(data)  # type: ignore[return-value]
    except Exception:
        return None


# ── Backend → Client events ───────────────────────────────────


class StateEvent(BaseModel):
    type: Literal["state"] = "state"
    state: str
    message: str = ""


class AudioLevelEvent(BaseModel):
    type: Literal["audio_level"] = "audio_level"
    rms: float
    peak: float
    speaking: bool = False


class TranscriptEvent(BaseModel):
    type: Literal["transcript"] = "transcript"
    text: str


class ToolStartedEvent(BaseModel):
    type: Literal["tool_started"] = "tool_started"
    tool: str
    summary: str


class ToolFinishedEvent(BaseModel):
    type: Literal["tool_finished"] = "tool_finished"
    tool: str
    success: bool
    summary: str
    output: str = ""


class ToolApprovalRequiredEvent(BaseModel):
    type: Literal["tool_approval_required"] = "tool_approval_required"
    tool: str
    summary: str
    command: str
    risk: str = "medium"
    detail: str = ""
    blocked: bool = False


class AnswerStartEvent(BaseModel):
    type: Literal["answer_start"] = "answer_start"


class AnswerDeltaEvent(BaseModel):
    type: Literal["answer_delta"] = "answer_delta"
    delta: str


class AnswerDoneEvent(BaseModel):
    type: Literal["answer_done"] = "answer_done"
    text: str


class ScreenReadyEvent(BaseModel):
    type: Literal["screen_ready"] = "screen_ready"
    context_id: str
    image_path: str
    width: int = 0
    height: int = 0


class ConversationClearedEvent(BaseModel):
    type: Literal["conversation_cleared"] = "conversation_cleared"


class SettingsEvent(BaseModel):
    type: Literal["settings"] = "settings"
    config: dict[str, Any]
    audio_devices: list[dict[str, Any]] = Field(default_factory=list)
    capabilities: dict[str, bool] = Field(default_factory=dict)


class ProviderTestResultEvent(BaseModel):
    type: Literal["provider_test_result"] = "provider_test_result"
    ok: bool
    message: str


class AudioTestLevelEvent(BaseModel):
    type: Literal["audio_test_level"] = "audio_test_level"
    rms: float
    peak: float
    speech_detected: bool


class ErrorEvent(BaseModel):
    type: Literal["error"] = "error"
    message: str


BackendEvent = (
    StateEvent
    | AudioLevelEvent
    | TranscriptEvent
    | ToolStartedEvent
    | ToolFinishedEvent
    | ToolApprovalRequiredEvent
    | AnswerStartEvent
    | AnswerDeltaEvent
    | AnswerDoneEvent
    | ScreenReadyEvent
    | ConversationClearedEvent
    | SettingsEvent
    | ProviderTestResultEvent
    | AudioTestLevelEvent
    | ErrorEvent
)


def serialize_event(event: BackendEvent) -> str:
    return event.model_dump_json()
