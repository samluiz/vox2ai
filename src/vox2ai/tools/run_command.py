"""Shell command tool routed through vox2ai.commands safety checks."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from vox2ai.agent.tools_base import RiskLevel, Tool, ToolResult
from vox2ai.commands import is_blocked, run_command
from vox2ai.config import SafetyConfig
from vox2ai.errors import CommandExecutionError


class RunCommandTool(Tool):
    """Run a shell command on the user's PC (gated by safety policy & approval)."""

    def __init__(self, safety: SafetyConfig) -> None:
        self._safety = safety

    @property
    def name(self) -> str:
        return "run_command"

    @property
    def description(self) -> str:
        return (
            "Run a shell command on this Linux machine (git, systemctl, files, system info, etc.). "
            "Prefer simple, direct commands. Destructive commands are blocked."
        )

    @property
    def risk_level(self) -> RiskLevel:
        return RiskLevel.WRITE

    @property
    def parameters_schema(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "command": {
                    "type": "string",
                    "description": "The shell command to run.",
                },
            },
            "required": ["command"],
        }

    def summarize(self, args: dict[str, Any]) -> str:
        cmd = str(args.get("command", "")).strip()
        return cmd if len(cmd) <= 80 else cmd[:77] + "..."

    def execute(self, command: str = "", **_kwargs: Any) -> ToolResult:
        cmd = command.strip()
        if not cmd:
            return ToolResult(success=False, output="", error="Empty command.")
        if is_blocked(cmd, self._safety):
            return ToolResult(
                success=False,
                output="",
                error=f"Command blocked by safety policy: {cmd}",
            )

        cwd = Path(self._safety.working_directory).expanduser()
        if not cwd.exists():
            cwd = Path.home()

        try:
            result = run_command(
                command=cmd,
                working_directory=cwd,
                timeout_seconds=self._safety.timeout_seconds,
                max_output_chars=self._safety.max_output_chars,
            )
        except CommandExecutionError as exc:
            return ToolResult(success=False, output="", error=str(exc))

        if result.timed_out:
            return ToolResult(
                success=False,
                output=result.stdout.strip(),
                error=f"Command timed out after {self._safety.timeout_seconds}s.",
            )

        parts: list[str] = []
        if result.stdout.strip():
            parts.append(result.stdout.strip())
        if result.stderr.strip():
            parts.append(f"stderr:\n{result.stderr.strip()}")
        output = "\n".join(parts) or f"(exited with code {result.exit_code})"
        return ToolResult(
            success=result.exit_code == 0,
            output=output,
            error=result.stderr.strip() if result.exit_code != 0 else "",
        )
