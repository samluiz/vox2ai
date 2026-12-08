"""Explicit registry of the 5 core PC-agent tools."""

from __future__ import annotations

from typing import Any

from vox2ai.agent.tools_base import Tool
from vox2ai.config import SafetyConfig
from vox2ai.tools.clipboard import ClipboardTool
from vox2ai.tools.filesystem import ReadFileTool, WriteFileTool
from vox2ai.tools.open_target import OpenTargetTool
from vox2ai.tools.run_command import RunCommandTool


class ToolRegistry:
    """Holds the active set of tools exposed to the unified agent."""

    def __init__(self, tools: list[Tool] | None = None) -> None:
        self._tools: dict[str, Tool] = {}
        for tool in tools or []:
            self.register(tool)

    def register(self, tool: Tool) -> None:
        self._tools[tool.name] = tool

    def get(self, name: str) -> Tool | None:
        return self._tools.get(name)

    def available(self) -> list[Tool]:
        return list(self._tools.values())

    def openai_schemas(self) -> list[dict[str, Any]]:
        return [tool.to_openai_schema() for tool in self._tools.values()]


def build_default_registry(safety: SafetyConfig) -> ToolRegistry:
    """Create the default 5-tool PC agent registry."""
    return ToolRegistry(
        [
            RunCommandTool(safety),
            ReadFileTool(),
            WriteFileTool(),
            ClipboardTool(),
            OpenTargetTool(),
        ]
    )
