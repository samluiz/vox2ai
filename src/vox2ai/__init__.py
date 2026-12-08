"""vox2ai — simple, GNOME-native voice & text AI desktop agent."""

from vox2ai.agent import AgentLoop, ApprovalRequest, ToolRegistry, build_default_registry
from vox2ai.commands import (
    CommandResult,
    classify_command_risk,
    is_blocked,
    is_safe_command,
    requires_approval,
    run_command,
)
from vox2ai.config import (
    AppConfig,
    LLMConfig,
    SafetyConfig,
    ServerConfig,
    VoiceConfig,
    config_path,
    ensure_config,
    load_config,
    save_config,
)
from vox2ai.errors import (
    AgentError,
    AudioError,
    CommandExecutionError,
    ConfigError,
    LLMError,
    TranscriptionError,
    Vox2AIError,
)

__all__ = [
    "AgentError",
    "AgentLoop",
    "ApprovalRequest",
    "AppConfig",
    "AudioError",
    "CommandExecutionError",
    "CommandResult",
    "ConfigError",
    "LLMConfig",
    "LLMError",
    "SafetyConfig",
    "ServerConfig",
    "ToolRegistry",
    "TranscriptionError",
    "VoiceConfig",
    "Vox2AIError",
    "build_default_registry",
    "classify_command_risk",
    "config_path",
    "ensure_config",
    "is_blocked",
    "is_safe_command",
    "load_config",
    "requires_approval",
    "run_command",
    "save_config",
]
