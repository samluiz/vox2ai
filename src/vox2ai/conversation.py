"""In-memory session conversation history for the unified agent."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

Role = Literal["user", "assistant"]


@dataclass
class ConversationMemory:
    """Always-on, bounded in-memory chat history (cleared on New Chat)."""

    max_turns: int = 10
    messages: list[dict[str, str]] = field(default_factory=list)

    @property
    def max_messages(self) -> int:
        return max(2, self.max_turns * 2)

    def append(self, role: Role, content: str) -> None:
        text = content.strip()
        if not text:
            return
        self.messages.append({"role": role, "content": text})
        if len(self.messages) > self.max_messages:
            self.messages = self.messages[-self.max_messages :]

    def as_chat_messages(self) -> list[dict[str, str]]:
        return [dict(m) for m in self.messages]

    def clear(self) -> None:
        self.messages.clear()
