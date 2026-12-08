"""Tests for shell safety rules and the 5 core PC tools."""

from __future__ import annotations

from pathlib import Path

from vox2ai.agent.tool_registry import build_default_registry
from vox2ai.commands import (
    classify_command_risk,
    is_blocked,
    is_safe_command,
    requires_approval,
)
from vox2ai.config import SafetyConfig
from vox2ai.tools.filesystem import ReadFileTool, WriteFileTool
from vox2ai.tools.run_command import RunCommandTool


def test_blocked_patterns() -> None:
    safety = SafetyConfig()
    assert is_blocked("rm -rf /tmp/foo", safety) is True
    assert is_blocked("sudo dnf upgrade", safety) is True
    assert is_blocked("git reset --hard HEAD~1", safety) is True
    assert is_blocked("ls -la", safety) is False


def test_is_safe_command_rejects_chaining_and_redirection() -> None:
    assert is_safe_command("ls -la") is True
    assert is_safe_command("git status") is True
    assert is_safe_command("uname -a") is True

    # Chaining, pipes, subshells, and redirection must NEVER be treated as safe read-only.
    assert is_safe_command("ls; rm -rf /") is False
    assert is_safe_command("ls && touch /tmp/x") is False
    assert is_safe_command("echo hi > /tmp/x") is False
    assert is_safe_command("ls $(whoami)") is False
    assert is_safe_command("ls | sh") is False
    assert is_safe_command("find . -delete") is False


def test_requires_approval_policies() -> None:
    ask_cfg = SafetyConfig(command_approval="ask")
    safe_cfg = SafetyConfig(command_approval="safe_only")

    assert requires_approval("ls -la", ask_cfg) is True
    assert requires_approval("ls -la", safe_cfg) is False
    assert requires_approval("mv a b", safe_cfg) is True


def test_classify_command_risk() -> None:
    assert classify_command_risk("ls -la") == "low"
    assert classify_command_risk("mv a b") == "medium"
    assert classify_command_risk("rm -rf /tmp/x") == "high"


def test_default_registry_has_five_tools_with_schemas() -> None:
    registry = build_default_registry(SafetyConfig())
    names = {t.name for t in registry.available()}
    assert names == {"run_command", "read_file", "write_file", "clipboard", "open_target"}
    schemas = registry.openai_schemas()
    assert len(schemas) == 5
    for schema in schemas:
        assert schema["type"] == "function"
        assert "parameters" in schema["function"]


def test_read_and_write_file_tools(tmp_path: Path) -> None:
    target = tmp_path / "notes.txt"
    writer = WriteFileTool()
    reader = ReadFileTool()

    res_w = writer.execute(path=str(target), content="hello vox2ai")
    assert res_w.success is True

    res_r = reader.execute(path=str(target))
    assert res_r.success is True
    assert res_r.output == "hello vox2ai"

    res_dir = reader.execute(path=str(tmp_path))
    assert res_dir.success is True
    assert "notes.txt" in res_dir.output


def test_run_command_tool_executes_and_blocks(tmp_path: Path) -> None:
    safety = SafetyConfig(working_directory=str(tmp_path))
    tool = RunCommandTool(safety)

    ok = tool.execute(command="echo hello")
    assert ok.success is True
    assert "hello" in ok.output

    blocked = tool.execute(command="rm -rf /")
    assert blocked.success is False
    assert "blocked" in blocked.error.lower()
