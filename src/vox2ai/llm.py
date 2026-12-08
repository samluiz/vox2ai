"""OpenAI-compatible LLM client with native tool calling and vision support."""

from __future__ import annotations

import base64
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from openai import (
    APIConnectionError,
    APIError,
    AuthenticationError,
    BadRequestError,
    OpenAI,
    RateLimitError,
)

from vox2ai.config import LLMConfig
from vox2ai.errors import LLMError
from vox2ai.providers import (
    get_template,
    resolve_api_key,
    resolve_base_url,
    resolve_model,
)


@dataclass(frozen=True)
class ToolCall:
    id: str
    name: str
    arguments: dict[str, Any]


@dataclass(frozen=True)
class LLMResponse:
    content: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)


def _parse_tool_arguments(raw: str | None) -> dict[str, Any]:
    if not raw or not raw.strip():
        return {}
    try:
        parsed = json.loads(raw)
        return parsed if isinstance(parsed, dict) else {}
    except json.JSONDecodeError:
        return {}


class LLMClient:
    """OpenAI-compatible Chat Completions client (OpenAI, OpenRouter, Ollama, LM Studio)."""

    def __init__(self, config: LLMConfig) -> None:
        self._config = config
        self._client: OpenAI | None = None

    def _get_client(self) -> OpenAI:
        if self._client is not None:
            return self._client

        base_url = resolve_base_url(self._config)
        if not base_url:
            raise LLMError("No base URL configured for custom provider.")

        template = get_template(self._config.provider)
        api_key = resolve_api_key(self._config)
        if template.requires_api_key and not api_key:
            raise LLMError(
                f"No API key configured for {template.display_name}. "
                f"Set {template.env_var} or paste your key in Settings."
            )

        self._client = OpenAI(
            api_key=api_key or "local",
            base_url=base_url,
            timeout=self._config.timeout_seconds,
        )
        return self._client

    def chat(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
    ) -> LLMResponse:
        """Send a multi-turn chat request with optional native tool definitions."""
        client = self._get_client()
        model = resolve_model(self._config)

        kwargs: dict[str, Any] = {
            "model": model,
            "messages": messages,
            "temperature": 0.2,
        }
        if tools:
            kwargs["tools"] = tools
            kwargs["tool_choice"] = "auto"

        try:
            response = client.chat.completions.create(**kwargs)
        except BadRequestError as exc:
            # Graceful fallback for local models that do not support tool calling.
            if tools and "tool" in str(exc).lower():
                kwargs.pop("tools", None)
                kwargs.pop("tool_choice", None)
                try:
                    response = client.chat.completions.create(**kwargs)
                except APIError as retry_exc:
                    raise LLMError(f"API error: {retry_exc}") from retry_exc
            else:
                raise LLMError(f"API error: {exc}") from exc
        except AuthenticationError as exc:
            raise LLMError("Authentication failed — check your API key.") from exc
        except RateLimitError as exc:
            raise LLMError("Rate limited by provider — try again shortly.") from exc
        except APIConnectionError as exc:
            raise LLMError(f"Could not connect to {resolve_base_url(self._config)}: {exc}") from exc
        except APIError as exc:
            raise LLMError(f"API error: {exc}") from exc

        if not response.choices:
            raise LLMError("LLM returned no choices.")

        message = response.choices[0].message
        content = (message.content or "").strip()
        tool_calls: list[ToolCall] = []
        for tc in message.tool_calls or []:
            fn = getattr(tc, "function", None)
            if fn is None:
                continue
            tool_calls.append(
                ToolCall(
                    id=tc.id,
                    name=fn.name,
                    arguments=_parse_tool_arguments(fn.arguments),
                )
            )

        if not content and not tool_calls:
            raise LLMError("LLM returned an empty response.")

        return LLMResponse(content=content, tool_calls=tool_calls)

    def complete_with_image(
        self,
        system_prompt: str,
        user_prompt: str,
        image_path: Path,
        mime_type: str = "image/png",
    ) -> str:
        """Ask a vision-capable model about a local screenshot."""
        client = self._get_client()
        model = resolve_model(self._config)
        try:
            encoded = base64.b64encode(image_path.read_bytes()).decode("ascii")
            response = client.chat.completions.create(
                model=model,
                messages=[
                    {"role": "system", "content": system_prompt},
                    {
                        "role": "user",
                        "content": [
                            {"type": "text", "text": user_prompt},
                            {
                                "type": "image_url",
                                "image_url": {"url": f"data:{mime_type};base64,{encoded}"},
                            },
                        ],
                    },
                ],
                temperature=0.2,
            )
        except AuthenticationError as exc:
            raise LLMError("Authentication failed — check your API key.") from exc
        except RateLimitError as exc:
            raise LLMError("Rate limited by provider — try again shortly.") from exc
        except APIConnectionError as exc:
            raise LLMError(f"Could not connect to {resolve_base_url(self._config)}: {exc}") from exc
        except APIError as exc:
            raise LLMError(f"Vision API error: {exc}") from exc

        content = (response.choices[0].message.content or "").strip() if response.choices else ""
        if not content:
            raise LLMError("Vision model returned an empty response.")
        return content
