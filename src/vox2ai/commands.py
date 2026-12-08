"""Shell command safety classification and execution."""

from __future__ import annotations

import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from vox2ai.config import SafetyConfig
from vox2ai.errors import CommandExecutionError

CommandRisk = Literal["low", "medium", "high"]

_SHELL_MUTATION_TOKENS = (";", "&&", "||", ">", "$(", "`", "\n")

_SAFE_PREFIXES = (
    "ls",
    "cat ",
    "head ",
    "tail ",
    "wc ",
    "stat ",
    "file ",
    "find ",
    "grep ",
    "rg ",
    "pwd",
    "whoami",
    "id",
    "hostname",
    "uname",
    "uptime",
    "date",
    "nproc",
    "free",
    "df",
    "du ",
    "ps",
    "pgrep ",
    "which ",
    "command -v ",
    "lspci",
    "lsusb",
    "ip ",
    "ss ",
    "journalctl",
    "systemctl status",
    "systemctl --user status",
    "git status",
    "git log",
    "git diff",
    "git branch",
    "echo ",
)


@dataclass(frozen=True)
class CommandResult:
    command: str
    exit_code: int
    stdout: str
    stderr: str
    timed_out: bool


def is_blocked(command: str, config: SafetyConfig) -> bool:
    """Return True if *command* matches any configured blocked pattern."""
    cmd_lower = command.lower()
    return any(pattern.lower() in cmd_lower for pattern in config.blocked_patterns)


def is_safe_command(command: str) -> bool:
    """Return True only for simple read-only commands without shell chaining/redirection."""
    cmd = command.strip()
    if not cmd:
        return False
    if any(tok in cmd for tok in _SHELL_MUTATION_TOKENS):
        return False
    if "|" in cmd:
        return False
    lower = cmd.lower()
    if " -exec " in lower or " -delete" in lower:
        return False
    return any(lower == prefix.strip() or lower.startswith(prefix) for prefix in _SAFE_PREFIXES)


def requires_approval(command: str, config: SafetyConfig) -> bool:
    """Return True when the user must explicitly approve *command* before running."""
    return not (config.command_approval == "safe_only" and is_safe_command(command))


def classify_command_risk(command: str) -> CommandRisk:
    """Classify shell command risk for the approval card."""
    cmd = command.strip().lower()
    high_markers = (
        "rm -rf",
        "rm -r",
        "mkfs",
        "dd ",
        "shutdown",
        "reboot",
        "docker compose down -v",
        "docker system prune",
        "chmod -r",
        "chown -r",
        "drop database",
        "truncate table",
    )
    if any(marker in cmd for marker in high_markers):
        return "high"

    medium_markers = (
        "sudo ",
        "dnf ",
        "apt ",
        "pacman ",
        "npm install",
        "pip install",
        "mv ",
        "cp ",
        "rm ",
        "chmod ",
        "chown ",
        "sed -i",
        "systemctl start",
        "systemctl stop",
        "systemctl restart",
        ">",
    )
    if any(marker in cmd for marker in medium_markers):
        return "medium"

    return "low"


def run_command(
    command: str,
    working_directory: Path,
    timeout_seconds: int = 30,
    max_output_chars: int = 12000,
) -> CommandResult:
    """Execute a shell command and return captured stdout/stderr."""
    cwd = working_directory.expanduser()
    try:
        proc = subprocess.run(
            command,
            shell=True,
            capture_output=True,
            text=True,
            timeout=timeout_seconds,
            cwd=cwd,
        )
        timed_out = False
        exit_code = proc.returncode
        stdout = str(proc.stdout or "")
        stderr = str(proc.stderr or "")
    except subprocess.TimeoutExpired as exc:
        timed_out = True
        exit_code = -1
        stdout = str(exc.stdout or "")
        stderr = str(exc.stderr or "")
    except FileNotFoundError as exc:
        raise CommandExecutionError(f"Working directory not found: {cwd}") from exc
    except OSError as exc:
        raise CommandExecutionError(f"Failed to execute command: {exc}") from exc

    if len(stdout) > max_output_chars:
        stdout = stdout[:max_output_chars] + "\n... [truncated]"
    if len(stderr) > max_output_chars:
        stderr = stderr[:max_output_chars] + "\n... [truncated]"

    return CommandResult(
        command=command,
        exit_code=exit_code,
        stdout=stdout,
        stderr=stderr,
        timed_out=timed_out,
    )
