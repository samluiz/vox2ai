"""Unified native tool-calling agent loop with real async user confirmation."""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from vox2ai.agent.prompt import build_system_prompt
from vox2ai.agent.sanitizer import sanitize_answer
from vox2ai.agent.tool_registry import ToolRegistry
from vox2ai.agent.tools_base import RiskLevel, Tool
from vox2ai.commands import CommandRisk, classify_command_risk, is_blocked, requires_approval
from vox2ai.config import SafetyConfig
from vox2ai.llm import LLMClient, ToolCall

log = logging.getLogger(__name__)

DEFAULT_MAX_ITERATIONS = 8


@dataclass(frozen=True)
class ApprovalRequest:
    tool: str
    summary: str
    command: str
    risk: CommandRisk
    detail: str


ApprovalCallback = Callable[[ApprovalRequest], Awaitable[bool]]


class AgentLoop:
    """Single unified agent for Q&A, chat follow-ups, and multi-step PC tool use."""

    def __init__(
        self,
        llm_client: LLMClient,
        tool_registry: ToolRegistry,
        safety: SafetyConfig,
        *,
        max_iterations: int = DEFAULT_MAX_ITERATIONS,
        on_tool_start: Callable[[str, str], None] | None = None,
        on_tool_finish: Callable[[str, bool, str, str], None] | None = None,
        request_approval: ApprovalCallback | None = None,
    ) -> None:
        self._llm = llm_client
        self._registry = tool_registry
        self._safety = safety
        self._max_iterations = max_iterations
        self._on_tool_start = on_tool_start
        self._on_tool_finish = on_tool_finish
        self._request_approval = request_approval
        self._cancelled = False

    def cancel(self) -> None:
        self._cancelled = True

    async def run(
        self,
        user_prompt: str,
        history: list[dict[str, str]] | None = None,
    ) -> str:
        """Run until the model answers directly or reaches *max_iterations*."""
        messages: list[dict[str, Any]] = [
            {"role": "system", "content": build_system_prompt(self._safety.working_directory)},
        ]
        if history:
            messages.extend(history)
        messages.append({"role": "user", "content": user_prompt})

        tools = self._registry.openai_schemas()

        for _step in range(self._max_iterations):
            if self._cancelled:
                return "Cancelled."

            response = await asyncio.to_thread(self._llm.chat, messages, tools)
            if self._cancelled:
                return "Cancelled."

            if not response.tool_calls:
                return sanitize_answer(response.content) or "Done."

            # Record assistant message containing tool_calls per OpenAI protocol.
            messages.append(
                {
                    "role": "assistant",
                    "content": response.content or None,
                    "tool_calls": [
                        {
                            "id": tc.id,
                            "type": "function",
                            "function": {
                                "name": tc.name,
                                "arguments": json.dumps(tc.arguments),
                            },
                        }
                        for tc in response.tool_calls
                    ],
                }
            )

            for tc in response.tool_calls:
                if self._cancelled:
                    return "Cancelled."
                tool_text = await self._handle_tool_call(tc)
                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": tc.id,
                        "content": tool_text,
                    }
                )

        return "Reached maximum tool steps without a final answer."

    async def _handle_tool_call(self, tc: ToolCall) -> str:
        tool = self._registry.get(tc.name)
        if tool is None:
            return f"Error: unknown tool '{tc.name}'."

        summary = tool.summarize(tc.arguments)

        # 1. Hard-block dangerous shell commands before anything else.
        if tool.name == "run_command":
            cmd = str(tc.arguments.get("command", "")).strip()
            if is_blocked(cmd, self._safety):
                msg = f"Blocked by safety policy: {cmd}"
                self._emit_tool_finish(tool.name, False, summary, msg)
                return f"Error: {msg}"

        # 2. Enforce real async user approval for mutating / unapproved actions.
        if self._needs_approval(tool, tc.arguments):
            if self._request_approval is None:
                msg = "Action requires user approval, which is unavailable in this mode."
                self._emit_tool_finish(tool.name, False, summary, msg)
                return f"Error: {msg}"

            req = self._build_approval_request(tool, tc.arguments, summary)
            approved = await self._request_approval(req)
            if self._cancelled:
                return "Cancelled."
            if not approved:
                self._emit_tool_finish(tool.name, False, summary, "Declined by user.")
                return "User declined this action."

        # 3. Execute tool in worker thread.
        self._emit_tool_start(tool.name, summary)
        result = await asyncio.to_thread(tool.execute, **tc.arguments)
        output_preview = (result.output or result.error)[:500]
        self._emit_tool_finish(tool.name, result.success, summary, output_preview)
        return result.to_message_text()

    def _needs_approval(self, tool: Tool, args: dict[str, Any]) -> bool:
        if tool.name == "run_command":
            cmd = str(args.get("command", "")).strip()
            return requires_approval(cmd, self._safety)
        if tool.name == "write_file":
            return True
        if tool.name == "open_target":
            return self._safety.command_approval == "ask"
        return tool.risk_level == RiskLevel.WRITE

    def _build_approval_request(
        self,
        tool: Tool,
        args: dict[str, Any],
        summary: str,
    ) -> ApprovalRequest:
        if tool.name == "run_command":
            cmd = str(args.get("command", "")).strip()
            return ApprovalRequest(
                tool=tool.name,
                summary=summary,
                command=cmd,
                risk=classify_command_risk(cmd),
                detail=f"Working directory: {self._safety.working_directory}",
            )
        if tool.name == "write_file":
            path = str(args.get("path", ""))
            content = str(args.get("content", ""))
            return ApprovalRequest(
                tool=tool.name,
                summary=summary,
                command=f"write_file {path}",
                risk="medium",
                detail=f"Writes {len(content)} characters to {path}",
            )
        target = str(args.get("target", ""))
        return ApprovalRequest(
            tool=tool.name,
            summary=summary,
            command=f"xdg-open {target}",
            risk="low",
            detail=f"Opens {target} in default desktop app",
        )

    def _emit_tool_start(self, tool: str, summary: str) -> None:
        if self._on_tool_start:
            self._on_tool_start(tool, summary)

    def _emit_tool_finish(self, tool: str, success: bool, summary: str, output: str) -> None:
        if self._on_tool_finish:
            self._on_tool_finish(tool, success, summary, output)
