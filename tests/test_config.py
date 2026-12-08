"""Tests for minimal config, legacy migration, auto-detection, and sanitization."""

from __future__ import annotations

from pathlib import Path

import pytest

from vox2ai.config import AppConfig, config_path, ensure_config, load_config, save_config
from vox2ai.secrets import FallbackStore, set_secret_store
from vox2ai.settings import needs_setup, sanitize_config


@pytest.fixture(autouse=True)
def _isolate_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    set_secret_store(FallbackStore())


def test_zero_config_defaults() -> None:
    cfg = load_config(auto_detect=True, probe_local=False)
    assert cfg.llm.provider == "openai"
    assert cfg.llm.model == "gpt-4.1-mini"
    assert cfg.safety.command_approval == "ask"
    assert cfg.server.port == 8765
    assert needs_setup(cfg) is True


def test_save_and_load_roundtrip() -> None:
    cfg = AppConfig()
    cfg.llm.provider = "openrouter"
    cfg.llm.model = "anthropic/claude-3.5-sonnet"
    cfg.llm.api_key = "sk-or-test-123456"
    cfg.voice.language = "pt"
    cfg.safety.command_approval = "safe_only"
    save_config(cfg)

    loaded = load_config(auto_detect=False)
    assert loaded.llm.provider == "openrouter"
    assert loaded.llm.model == "anthropic/claude-3.5-sonnet"
    assert loaded.voice.language == "pt"
    assert loaded.safety.command_approval == "safe_only"
    assert needs_setup(loaded) is False


def test_auto_detect_env_vars(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-auto-9999")
    cfg = load_config(auto_detect=True, probe_local=False)
    assert cfg.llm.provider == "openrouter"
    assert cfg.llm.model == "openai/gpt-4.1-mini"
    assert needs_setup(cfg) is False


def test_auto_detect_local_ollama(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("vox2ai.providers.probe_ollama_model", lambda: "qwen2.5:7b")
    cfg = load_config(auto_detect=True, probe_local=True)
    assert cfg.llm.provider == "ollama"
    assert cfg.llm.model == "qwen2.5:7b"
    assert needs_setup(cfg) is False


def test_migrate_legacy_config() -> None:
    path = config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        """
[assistant]
provider = "openai-compatible"
base_url = "https://openrouter.ai/api/v1"
api_key = "sk-legacy-123456"
model = "openai/gpt-4o-mini"

[voice]
language_mode = "force"
primary_language = "pt"
auto_finish_enabled = false

[commands]
approval_mode = "safe_only"
working_directory = "/tmp"

[backend_service]
port = 9001
"""
    )

    cfg = load_config(auto_detect=False)
    assert cfg.llm.provider == "openrouter"
    assert cfg.llm.model == "openai/gpt-4o-mini"
    assert cfg.llm.api_key == "sk-legacy-123456"
    assert cfg.voice.language == "pt"
    assert cfg.voice.auto_finish is False
    assert cfg.safety.command_approval == "safe_only"
    assert cfg.safety.working_directory == "/tmp"
    assert cfg.server.port == 9001


def test_sanitize_config_masks_api_key() -> None:
    cfg = AppConfig()
    cfg.llm.api_key = "sk-secret-value-9876"
    safe = sanitize_config(cfg)
    assert "api_key" not in safe["llm"]
    assert safe["llm"]["api_key_configured"] is True
    assert safe["llm"]["api_key_preview"] == "sk-s…9876"
    assert safe["needs_setup"] is False


def test_migrate_legacy_custom_base_url_preserved() -> None:
    path = config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        """
[assistant]
provider = "openai"
base_url = "https://custom-proxy.example.com/v1"
api_key = "sk-proxy-1234"
model = "gemini-3.7-flash"
"""
    )

    cfg = load_config(auto_detect=False)
    assert cfg.llm.provider == "custom"
    assert cfg.llm.base_url == "https://custom-proxy.example.com/v1"
    assert cfg.llm.model == "gemini-3.7-flash"


def test_ensure_config_writes_file() -> None:
    path = ensure_config()
    assert path.exists()
    cfg = load_config(auto_detect=False)
    assert cfg.llm.provider == "openai"
