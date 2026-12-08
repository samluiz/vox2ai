"""Desktop opener tool (xdg-open for URLs, files, and folders)."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path
from typing import Any

from vox2ai.agent.tools_base import RiskLevel, Tool, ToolResult


class OpenTargetTool(Tool):
    """Open a URL, file, or folder in the user's default desktop application."""

    @property
    def name(self) -> str:
        return "open_target"

    @property
    def description(self) -> str:
        return "Open a URL, file, or directory in the user's default desktop app (via xdg-open)."

    @property
    def risk_level(self) -> RiskLevel:
        return RiskLevel.WRITE

    @property
    def parameters_schema(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "target": {
                    "type": "string",
                    "description": "URL (https://...) or local file/folder path (supports ~).",
                },
            },
            "required": ["target"],
        }

    def summarize(self, args: dict[str, Any]) -> str:
        return f"Open {args.get('target', '')}"

    def execute(self, target: str = "", **_kwargs: Any) -> ToolResult:
        raw = target.strip()
        if not raw:
            return ToolResult(success=False, output="", error="No target provided.")
        if not shutil.which("xdg-open"):
            return ToolResult(success=False, output="", error="xdg-open is not installed.")

        resolved = (
            raw
            if raw.startswith(("http://", "https://", "mailto:", "file://"))
            else str(Path(raw).expanduser())
        )
        try:
            subprocess.Popen(
                ["xdg-open", resolved],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
            return ToolResult(success=True, output=f"Opened {resolved}")
        except Exception as exc:
            return ToolResult(success=False, output="", error=str(exc))
