"""Provider templates, credential resolution, and connection testing."""

from __future__ import annotations

import os
from dataclasses import dataclass

import httpx

from vox2ai.config import LLMConfig, ProviderId
from vox2ai.secrets import get_secret_store


@dataclass(frozen=True)
class ProviderTemplate:
    provider_id: ProviderId
    display_name: str
    base_url: str
    default_model: str
    env_var: str
    requires_api_key: bool


PROVIDER_TEMPLATES: dict[ProviderId, ProviderTemplate] = {
    "openai": ProviderTemplate(
        provider_id="openai",
        display_name="OpenAI",
        base_url="https://api.openai.com/v1",
        default_model="gpt-4.1-mini",
        env_var="OPENAI_API_KEY",
        requires_api_key=True,
    ),
    "openrouter": ProviderTemplate(
        provider_id="openrouter",
        display_name="OpenRouter",
        base_url="https://openrouter.ai/api/v1",
        default_model="openai/gpt-4.1-mini",
        env_var="OPENROUTER_API_KEY",
        requires_api_key=True,
    ),
    "ollama": ProviderTemplate(
        provider_id="ollama",
        display_name="Ollama (Local)",
        base_url="http://127.0.0.1:11434/v1",
        default_model="llama3.2",
        env_var="OLLAMA_API_KEY",
        requires_api_key=False,
    ),
    "lmstudio": ProviderTemplate(
        provider_id="lmstudio",
        display_name="LM Studio (Local)",
        base_url="http://127.0.0.1:1234/v1",
        default_model="local-model",
        env_var="LMSTUDIO_API_KEY",
        requires_api_key=False,
    ),
    "custom": ProviderTemplate(
        provider_id="custom",
        display_name="Custom OpenAI-Compatible",
        base_url="",
        default_model="gpt-4.1-mini",
        env_var="OPENAI_API_KEY",
        requires_api_key=False,
    ),
}


def get_template(provider_id: str) -> ProviderTemplate:
    for key, template in PROVIDER_TEMPLATES.items():
        if key == provider_id:
            return template
    return PROVIDER_TEMPLATES["openai"]


def resolve_base_url(config: LLMConfig) -> str:
    if config.base_url.strip():
        return config.base_url.strip().rstrip("/")
    return get_template(config.provider).base_url.rstrip("/")


def resolve_model(config: LLMConfig) -> str:
    if config.model.strip():
        return config.model.strip()
    return get_template(config.provider).default_model


def resolve_api_key(config: LLMConfig, override: str | None = None) -> str:
    """Resolve an API key from explicit override, env var, keyring, or config."""
    template = get_template(config.provider)
    env_var = config.api_key_env.strip() or template.env_var
    candidates = (
        override,
        config.api_key,
        os.environ.get(env_var) if env_var else None,
        get_secret_store().get("api_key"),
    )
    for candidate in candidates:
        key = (candidate or "").strip()
        if key:
            return key
    return ""


def is_provider_configured(config: LLMConfig) -> bool:
    template = get_template(config.provider)
    if not resolve_base_url(config) or not resolve_model(config):
        return False
    if not template.requires_api_key:
        return True
    return bool(resolve_api_key(config))


def probe_ollama_model(timeout: float = 0.4) -> str | None:
    """Return the first installed Ollama model name if Ollama is running locally."""
    try:
        resp = httpx.get("http://127.0.0.1:11434/api/tags", timeout=timeout)
        if resp.status_code != 200:
            return None
        models = resp.json().get("models", [])
        if isinstance(models, list) and models:
            name = models[0].get("name")
            if isinstance(name, str) and name.strip():
                return name.strip()
    except Exception:
        return None
    return None


def test_provider_connection(config: LLMConfig) -> tuple[bool, str]:
    """Quick connectivity & auth check against the configured LLM endpoint."""
    base_url = resolve_base_url(config)
    if not base_url:
        return False, "Base URL is required for custom providers."

    template = get_template(config.provider)
    api_key = resolve_api_key(config)
    if template.requires_api_key and not api_key:
        return False, f"No API key configured (set {template.env_var} or paste one in Settings)."

    headers: dict[str, str] = {"Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"

    probe_url = (
        f"{base_url[:-3]}/api/tags"
        if config.provider == "ollama" and base_url.endswith("/v1")
        else f"{base_url}/models"
    )
    try:
        resp = httpx.get(probe_url, headers=headers, timeout=8.0)
        if resp.status_code == 200:
            return True, f"Connected to {template.display_name} ({resolve_model(config)})."
        if resp.status_code in (401, 403):
            return False, "Authentication failed — check your API key."
        return False, f"Provider returned HTTP {resp.status_code}."
    except httpx.ConnectError:
        return False, f"Could not reach {base_url}."
    except httpx.TimeoutException:
        return False, f"Timed out connecting to {base_url}."
    except Exception as exc:
        return False, f"Connection error: {exc}"
