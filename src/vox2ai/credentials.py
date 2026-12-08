"""Credential helpers (thin wrapper around providers.resolve_api_key)."""

from __future__ import annotations

from vox2ai.config import LLMConfig
from vox2ai.providers import resolve_api_key

__all__ = ["resolve_api_key", "LLMConfig"]
