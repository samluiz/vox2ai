"""Base tool interface with native OpenAI function-calling schema support."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from enum import StrEnum
from typing import Any


class RiskLevel(StrEnum):
    READ_ONLY = "read_only"
    WRITE = "write"


@dataclass(frozen=True)
class ToolResult:
    success: bool
    output: str
    error: str = ""

    def to_message_text(self) -> str:
        if self.success:
            return self.output or "(no output)"
        if self.output:
            return f"Error: {self.error}\n{self.output}"
        return f"Error: {self.error or 'Tool execution failed'}"


class Tool(ABC):
    """Base class for all vox2ai PC-agent tools."""

    @property
    @abstractmethod
    def name(self) -> str:
        """Unique function name exposed to the model."""

    @property
    @abstractmethod
    def description(self) -> str:
        """Concise description of what this tool does."""

    @property
    @abstractmethod
    def risk_level(self) -> RiskLevel:
        """Whether this tool only reads state or can mutate the PC."""

    @property
    @abstractmethod
    def parameters_schema(self) -> dict[str, Any]:
        """JSON Schema for function arguments."""

    def summarize(self, _args: dict[str, Any]) -> str:
        """Short human-readable summary shown in the UI pill / approval card."""
        return self.name

    def to_openai_schema(self) -> dict[str, Any]:
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self.parameters_schema,
            },
        }

    @abstractmethod
    def execute(self, **kwargs: Any) -> ToolResult:
        """Execute the tool synchronously (called in a worker thread)."""
