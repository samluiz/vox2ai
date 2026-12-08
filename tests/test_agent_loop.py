"""Tests for the unified native tool-calling AgentLoop and output sanitizer."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from vox2ai.agent.loop import AgentLoop, ApprovalRequest
from vox2ai.agent.sanitizer import sanitize_answer
from vox2ai.agent.tool_registry import build_default_registry
from vox2ai.config import SafetyConfig
from vox2ai.llm import LLMResponse, ToolCall


class FakeLLM:
    def __init__(self, responses: list[LLMResponse]) -> None:
        self._responses = list(responses)
        self.calls: list[list[dict[str, Any]]] = []

    def chat(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
    ) -> LLMResponse:
        self.calls.append(list(messages))
        assert tools is not None and len(tools) > 0
        return self._responses.pop(0)


@pytest.mark.asyncio
async def test_direct_answer_without_tools() -> None:
    llm = FakeLLM([LLMResponse(content="42")])
    safety = SafetyConfig()
    loop = AgentLoop(llm, build_default_registry(safety), safety)  # type: ignore[arg-type]

    answer = await loop.run("What is 6 * 7?")
    assert answer == "42"
    assert len(llm.calls) == 1


@pytest.mark.asyncio
async def test_read_file_runs_without_approval(tmp_path: Path) -> None:
    note = tmp_path / "hello.txt"
    note.write_text("secret note")
    approvals: list[ApprovalRequest] = []

    async def on_approve(req: ApprovalRequest) -> bool:
        approvals.append(req)
        return True

    llm = FakeLLM(
        [
            LLMResponse(
                tool_calls=[
                    ToolCall(id="tc1", name="read_file", arguments={"path": str(note)}),
                ]
            ),
            LLMResponse(content="The file says: secret note."),
        ]
    )
    safety = SafetyConfig(working_directory=str(tmp_path))
    loop = AgentLoop(
        llm,  # type: ignore[arg-type]
        build_default_registry(safety),
        safety,
        request_approval=on_approve,
    )

    answer = await loop.run("Read hello.txt")
    assert "secret note" in answer
    assert approvals == []


@pytest.mark.asyncio
async def test_run_command_pauses_for_approval_and_executes(tmp_path: Path) -> None:
    approvals: list[ApprovalRequest] = []

    async def approve(req: ApprovalRequest) -> bool:
        approvals.append(req)
        return True

    llm = FakeLLM(
        [
            LLMResponse(
                tool_calls=[
                    ToolCall(id="tc1", name="run_command", arguments={"command": "echo ok"}),
                ]
            ),
            LLMResponse(content="Command printed ok."),
        ]
    )
    safety = SafetyConfig(command_approval="ask", working_directory=str(tmp_path))
    loop = AgentLoop(
        llm,  # type: ignore[arg-type]
        build_default_registry(safety),
        safety,
        request_approval=approve,
    )

    answer = await loop.run("Run echo ok")
    assert answer == "Command printed ok."
    assert len(approvals) == 1
    assert approvals[0].command == "echo ok"
    # Verify tool output reached the LLM on step 2.
    tool_msgs = [m for m in llm.calls[1] if m.get("role") == "tool"]
    assert "ok" in tool_msgs[0]["content"]


@pytest.mark.asyncio
async def test_denied_tool_does_not_execute(tmp_path: Path) -> None:
    target = tmp_path / "should_not_exist.txt"

    async def deny(_req: ApprovalRequest) -> bool:
        return False

    llm = FakeLLM(
        [
            LLMResponse(
                tool_calls=[
                    ToolCall(
                        id="tc1",
                        name="write_file",
                        arguments={"path": str(target), "content": "nope"},
                    )
                ]
            ),
            LLMResponse(content="Okay, I skipped writing the file."),
        ]
    )
    safety = SafetyConfig(working_directory=str(tmp_path))
    loop = AgentLoop(
        llm,  # type: ignore[arg-type]
        build_default_registry(safety),
        safety,
        request_approval=deny,
    )

    answer = await loop.run("Write a file")
    assert not target.exists()
    assert "skipped" in answer.lower()


@pytest.mark.asyncio
async def test_blocked_command_never_requests_approval_or_runs(tmp_path: Path) -> None:
    approval_called = False

    async def approve(_req: ApprovalRequest) -> bool:
        nonlocal approval_called
        approval_called = True
        return True

    llm = FakeLLM(
        [
            LLMResponse(
                tool_calls=[
                    ToolCall(id="tc1", name="run_command", arguments={"command": "rm -rf /tmp/x"}),
                ]
            ),
            LLMResponse(content="That command is blocked."),
        ]
    )
    safety = SafetyConfig(working_directory=str(tmp_path))
    loop = AgentLoop(
        llm,  # type: ignore[arg-type]
        build_default_registry(safety),
        safety,
        request_approval=approve,
    )

    answer = await loop.run("Delete everything")
    assert approval_called is False
    assert "blocked" in answer.lower()


@pytest.mark.asyncio
async def test_safe_only_auto_runs_read_only_command(tmp_path: Path) -> None:
    approvals: list[ApprovalRequest] = []

    async def approve(req: ApprovalRequest) -> bool:
        approvals.append(req)
        return True

    llm = FakeLLM(
        [
            LLMResponse(
                tool_calls=[
                    ToolCall(id="tc1", name="run_command", arguments={"command": "pwd"}),
                ]
            ),
            LLMResponse(content="Checked directory."),
        ]
    )
    safety = SafetyConfig(command_approval="safe_only", working_directory=str(tmp_path))
    loop = AgentLoop(
        llm,  # type: ignore[arg-type]
        build_default_registry(safety),
        safety,
        request_approval=approve,
    )

    answer = await loop.run("Where am I?")
    assert answer == "Checked directory."
    assert approvals == []


def test_sanitizer_strips_xml_tags_and_preserves_markdown_code() -> None:
    raw = "<thinking>internal plan</thinking>\nHere is the command:\n```bash\nls -la\n```"
    cleaned = sanitize_answer(raw)
    assert "internal plan" not in cleaned
    assert "```bash" in cleaned
    assert "ls -la" in cleaned

    code_only = "```python\nprint('hi')\n```"
    assert sanitize_answer(code_only) == code_only
