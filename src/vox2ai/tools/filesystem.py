"""Minimal filesystem tools: read_file and write_file."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from vox2ai.agent.tools_base import RiskLevel, Tool, ToolResult

_MAX_READ_CHARS = 32000


class ReadFileTool(Tool):
    """Read a text file or list a directory's entries."""

    @property
    def name(self) -> str:
        return "read_file"

    @property
    def description(self) -> str:
        return "Read a file's contents (or list entries if path is a directory)."

    @property
    def risk_level(self) -> RiskLevel:
        return RiskLevel.READ_ONLY

    @property
    def parameters_schema(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "path": {
                    "type": "string",
                    "description": "File or directory path (supports ~).",
                },
            },
            "required": ["path"],
        }

    def summarize(self, args: dict[str, Any]) -> str:
        return f"Read {args.get('path', '')}"

    def execute(self, path: str = "", **_kwargs: Any) -> ToolResult:
        if not path.strip():
            return ToolResult(success=False, output="", error="No path provided.")
        try:
            target = Path(path).expanduser().resolve()
            if not target.exists():
                return ToolResult(success=False, output="", error=f"Not found: {path}")
            if target.is_dir():
                entries = [
                    f"{'[dir] ' if item.is_dir() else ''}{item.name}"
                    for item in sorted(target.iterdir())[:200]
                ]
                return ToolResult(success=True, output="\n".join(entries) or "(empty directory)")
            content = target.read_text(errors="replace")
            if len(content) > _MAX_READ_CHARS:
                content = content[:_MAX_READ_CHARS] + "\n... (truncated)"
            return ToolResult(success=True, output=content)
        except Exception as exc:
            return ToolResult(success=False, output="", error=str(exc))


class WriteFileTool(Tool):
    """Write text content to a file (always requires user approval)."""

    @property
    def name(self) -> str:
        return "write_file"

    @property
    def description(self) -> str:
        return "Write text content to a file, creating parent directories if needed."

    @property
    def risk_level(self) -> RiskLevel:
        return RiskLevel.WRITE

    @property
    def parameters_schema(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "path": {
                    "type": "string",
                    "description": "Destination file path (supports ~).",
                },
                "content": {
                    "type": "string",
                    "description": "Full text content to write.",
                },
            },
            "required": ["path", "content"],
        }

    def summarize(self, args: dict[str, Any]) -> str:
        return f"Write {args.get('path', '')}"

    def execute(self, path: str = "", content: str = "", **_kwargs: Any) -> ToolResult:
        if not path.strip():
            return ToolResult(success=False, output="", error="No path provided.")
        try:
            target = Path(path).expanduser().resolve()
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content)
            return ToolResult(success=True, output=f"Wrote {len(content)} characters to {target}")
        except Exception as exc:
            return ToolResult(success=False, output="", error=str(exc))
