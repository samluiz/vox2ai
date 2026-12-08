"""Minimal configuration for vox2ai.

Single source of truth stored at ``~/.config/vox2ai/config.toml``.
Supports zero-config startup via environment variables or local Ollama,
and gracefully migrates legacy ``[assistant]`` / ``[commands]`` configs.
"""

from __future__ import annotations

import os
import tomllib
from pathlib import Path
from typing import Any, Literal

import tomli_w
from platformdirs import user_config_dir
from pydantic import BaseModel, Field, field_validator

from vox2ai.errors import ConfigError

_APP_NAME = "vox2ai"

ProviderId = Literal["openai", "openrouter", "ollama", "lmstudio", "custom"]
ApprovalPolicy = Literal["ask", "safe_only"]

DEFAULT_BLOCKED_PATTERNS: list[str] = [
    "rm -rf",
    "rm -r",
    "rm ",
    "sudo ",
    "shutdown",
    "reboot",
    "mkfs",
    "dd ",
    "chmod -r",
    "chown -r",
    "git reset --hard",
    "git clean -f",
    "docker system prune",
    "docker compose down -v",
]

DEFAULT_CONFIG_TOML = """\
[llm]
provider = "openai"
model = "gpt-4.1-mini"
base_url = ""
api_key = ""
supports_vision = true
timeout_seconds = 60

[voice]
whisper_model = "small"
language = "auto"
input_device = ""
auto_finish = true
silence_timeout_ms = 1800
voice_activity_threshold = 0.025

[safety]
command_approval = "ask"
timeout_seconds = 30
working_directory = "~"

[server]
host = "127.0.0.1"
port = 8765
"""


class LLMConfig(BaseModel):
    provider: ProviderId = "openai"
    model: str = "gpt-4.1-mini"
    base_url: str = ""
    api_key: str = ""
    api_key_env: str = ""
    supports_vision: bool = True
    timeout_seconds: int = 60

    @field_validator("base_url", "api_key", "api_key_env", "model")
    @classmethod
    def _strip(cls, v: str) -> str:
        return v.strip()

    @field_validator("timeout_seconds")
    @classmethod
    def _positive_timeout(cls, v: int) -> int:
        if v <= 0:
            raise ValueError("timeout_seconds must be positive")
        return v


class VoiceConfig(BaseModel):
    whisper_model: str = "small"
    language: str = "auto"
    input_device: str = ""
    auto_finish: bool = True
    silence_timeout_ms: int = 1800
    voice_activity_threshold: float = 0.025
    sample_rate: int = 16000
    min_duration_seconds: float = 0.5
    min_rms: float = 0.003

    @field_validator("whisper_model", "language", "input_device")
    @classmethod
    def _strip(cls, v: str) -> str:
        return v.strip()

    @field_validator("silence_timeout_ms", "sample_rate")
    @classmethod
    def _positive_int(cls, v: int) -> int:
        if v <= 0:
            raise ValueError("must be positive")
        return v

    @field_validator("voice_activity_threshold")
    @classmethod
    def _valid_threshold(cls, v: float) -> float:
        if not 0.001 <= v <= 0.5:
            raise ValueError("voice_activity_threshold must be between 0.001 and 0.5")
        return v


class SafetyConfig(BaseModel):
    command_approval: ApprovalPolicy = "ask"
    timeout_seconds: int = 30
    max_output_chars: int = 12000
    working_directory: str = "~"
    blocked_patterns: list[str] = Field(default_factory=lambda: list(DEFAULT_BLOCKED_PATTERNS))

    @field_validator("timeout_seconds", "max_output_chars")
    @classmethod
    def _positive(cls, v: int) -> int:
        if v <= 0:
            raise ValueError("must be positive")
        return v


class ServerConfig(BaseModel):
    host: str = "127.0.0.1"
    port: int = 8765

    @field_validator("port")
    @classmethod
    def _valid_port(cls, v: int) -> int:
        if not 0 <= v <= 65535:
            raise ValueError("port must be between 0 and 65535")
        return v


class AppConfig(BaseModel):
    llm: LLMConfig = Field(default_factory=LLMConfig)
    voice: VoiceConfig = Field(default_factory=VoiceConfig)
    safety: SafetyConfig = Field(default_factory=SafetyConfig)
    server: ServerConfig = Field(default_factory=ServerConfig)

    model_config = {"extra": "ignore"}


def config_path() -> Path:
    return Path(user_config_dir(_APP_NAME, ensure_exists=True)) / "config.toml"


def ensure_config(force: bool = False) -> Path:
    path = config_path()
    if path.exists() and not force:
        return path
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(DEFAULT_CONFIG_TOML)
    return path


def _infer_provider(raw_provider: str, base_url: str) -> ProviderId:
    url = base_url.strip().lower()
    if "openrouter.ai" in url:
        return "openrouter"
    if "11434" in url or "ollama" in url:
        return "ollama"
    if "1234" in url:
        return "lmstudio"
    if url and "api.openai.com" not in url:
        return "custom"
    p = raw_provider.strip().lower()
    if p in ("openai", "openrouter", "ollama", "lmstudio", "custom"):
        return p  # type: ignore[return-value]
    return "openai"


def _migrate_legacy_data(data: dict[str, Any]) -> dict[str, Any]:
    """Migrate older config.toml schemas ([assistant], [commands], [backend_service])."""
    out: dict[str, Any] = dict(data)

    if "llm" not in out and isinstance(out.get("assistant"), dict):
        old = out["assistant"]
        base_url = str(old.get("base_url", "")).strip()
        provider = _infer_provider(str(old.get("provider", "")), base_url)
        out["llm"] = {
            "provider": provider,
            "model": str(old.get("model", "gpt-4.1-mini")),
            "base_url": "" if provider in ("openai", "openrouter") else base_url,
            "api_key": str(old.get("api_key", "")),
            "api_key_env": str(old.get("api_key_env", "")),
            "timeout_seconds": int(old.get("timeout_seconds", 60)),
        }

    if isinstance(out.get("voice"), dict):
        voice = dict(out["voice"])
        if "auto_finish" not in voice and "auto_finish_enabled" in voice:
            voice["auto_finish"] = bool(voice["auto_finish_enabled"])
        if voice.get("language_mode") == "force" and voice.get("primary_language"):
            voice["language"] = str(voice["primary_language"])
        if isinstance(voice.get("voice_activity_threshold"), int | float):
            thr = float(voice["voice_activity_threshold"])
            if thr < 0.001:
                voice["voice_activity_threshold"] = 0.025
        out["voice"] = voice

    if "safety" not in out and isinstance(out.get("commands"), dict):
        old_cmd = out["commands"]
        approval = str(old_cmd.get("approval_mode", "ask"))
        out["safety"] = {
            "command_approval": "safe_only" if approval == "safe_only" else "ask",
            "timeout_seconds": int(old_cmd.get("timeout_seconds", 30)),
            "max_output_chars": int(old_cmd.get("max_output_chars", 12000)),
            "working_directory": str(old_cmd.get("working_directory", "~")),
            "blocked_patterns": list(old_cmd.get("blocked_patterns", DEFAULT_BLOCKED_PATTERNS)),
        }

    if "server" not in out and isinstance(out.get("backend_service"), dict):
        old_srv = out["backend_service"]
        out["server"] = {
            "host": str(old_srv.get("host", "127.0.0.1")),
            "port": int(old_srv.get("port", 8765)),
        }

    return out


def _auto_detect_llm(config: AppConfig, *, probe_local: bool = True) -> AppConfig:
    """Zero-config plug-and-play provider detection when nothing is configured yet."""
    from vox2ai.providers import probe_ollama_model, resolve_api_key

    # Keep user's explicit credentials or local provider choice.
    if config.llm.provider in ("ollama", "lmstudio"):
        return config
    if resolve_api_key(config.llm):
        return config

    # Check common environment variables automatically.
    if os.environ.get("OPENAI_API_KEY", "").strip():
        config.llm.provider = "openai"
        if not config.llm.model:
            config.llm.model = "gpt-4.1-mini"
        return config

    if os.environ.get("OPENROUTER_API_KEY", "").strip():
        config.llm.provider = "openrouter"
        config.llm.base_url = ""
        if config.llm.model in ("", "gpt-4.1-mini"):
            config.llm.model = "openai/gpt-4.1-mini"
        return config

    # Optionally detect a running local Ollama instance with at least one pulled model.
    if probe_local:
        ollama_model = probe_ollama_model()
        if ollama_model:
            config.llm.provider = "ollama"
            config.llm.base_url = ""
            config.llm.model = ollama_model
            return config

    return config


def load_config(*, auto_detect: bool = True, probe_local: bool = False) -> AppConfig:
    """Load config from ``config.toml``, falling back to smart zero-config defaults."""
    path = config_path()
    if not path.exists():
        cfg = AppConfig()
        return _auto_detect_llm(cfg, probe_local=probe_local) if auto_detect else cfg

    try:
        raw = tomllib.loads(path.read_text())
    except Exception as exc:
        raise ConfigError(f"Failed to parse {path}: {exc}") from exc

    migrated = _migrate_legacy_data(raw)
    try:
        cfg = AppConfig.model_validate(migrated)
    except Exception as exc:
        raise ConfigError(f"Invalid configuration in {path}: {exc}") from exc

    return _auto_detect_llm(cfg, probe_local=probe_local) if auto_detect else cfg


def save_config(config: AppConfig) -> Path:
    """Persist config cleanly to ``config.toml``."""
    path = config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = config.model_dump(mode="python")
    path.write_text(tomli_w.dumps(payload))
    return path
