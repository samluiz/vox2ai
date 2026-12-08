"""Output sanitizer — strips leaked internal tool/thinking tags without harming Markdown."""

from __future__ import annotations

import re

_LEAK_PATTERNS: list[re.Pattern[str]] = [
    re.compile(r"<tool_call[^>]*>.*?</tool_call>", re.DOTALL | re.IGNORECASE),
    re.compile(r"<function_call[^>]*>.*?</function_call>", re.DOTALL | re.IGNORECASE),
    re.compile(r"<thinking>.*?</thinking>", re.DOTALL | re.IGNORECASE),
    re.compile(r"<scratchpad>.*?</scratchpad>", re.DOTALL | re.IGNORECASE),
    re.compile(
        r"</?(?:tool_call|function_call|invoke|parameter|thinking|scratchpad)\b[^>]*>",
        re.IGNORECASE,
    ),
]


def sanitize_answer(text: str) -> str:
    """Remove accidental XML reasoning/tool tags while preserving normal Markdown & code blocks."""
    if not text or not text.strip():
        return ""
    cleaned = text
    for pattern in _LEAK_PATTERNS:
        cleaned = pattern.sub("", cleaned)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned).strip()
    return cleaned
