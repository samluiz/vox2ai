"""Sanitized config serialization for the GNOME frontend."""

from __future__ import annotations

from typing import Any

from vox2ai.config import AppConfig
from vox2ai.providers import (
    PROVIDER_TEMPLATES,
    is_provider_configured,
    resolve_api_key,
    resolve_base_url,
    resolve_model,
)
from vox2ai.secrets import mask_api_key


def needs_setup(config: AppConfig) -> bool:
    """Return True when the LLM provider still needs an API key or base URL."""
    return not is_provider_configured(config.llm)


def sanitize_config(config: AppConfig) -> dict[str, Any]:
    """Return a frontend-safe view of AppConfig (never exposes raw API keys)."""
    key = resolve_api_key(config.llm)
    return {
        "llm": {
            "provider": config.llm.provider,
            "model": resolve_model(config.llm),
            "base_url": config.llm.base_url,
            "resolved_base_url": resolve_base_url(config.llm),
            "supports_vision": config.llm.supports_vision,
            "api_key_configured": bool(key),
            "api_key_preview": mask_api_key(key) or "",
        },
        "voice": {
            "whisper_model": config.voice.whisper_model,
            "language": config.voice.language,
            "input_device": config.voice.input_device,
            "auto_finish": config.voice.auto_finish,
            "silence_timeout_ms": config.voice.silence_timeout_ms,
            "voice_activity_threshold": config.voice.voice_activity_threshold,
        },
        "safety": {
            "command_approval": config.safety.command_approval,
            "working_directory": config.safety.working_directory,
        },
        "server": {
            "host": config.server.host,
            "port": config.server.port,
        },
        "providers": [
            {
                "id": t.provider_id,
                "name": t.display_name,
                "default_model": t.default_model,
                "requires_api_key": t.requires_api_key,
            }
            for t in PROVIDER_TEMPLATES.values()
        ],
        "needs_setup": needs_setup(config),
    }
