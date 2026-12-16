"""What the agents return, and reading their last words."""

from __future__ import annotations

import re
from enum import StrEnum
from typing import Any

from langchain_core.messages import AIMessage

THINKING = re.compile(r"<think>.*?</think>", re.DOTALL)
RECURSION_LIMIT = 80


class RunStatus(StrEnum):
    FINISHED = "finished"
    PARTIAL = "partial"  # stopped by its budget, with what it had built
    FAILED = "failed"


def final_text(result: dict[str, Any]) -> str:
    """What the agent said last, as plain text, without a thinking model's thoughts."""
    for message in reversed(result.get("messages", [])):
        if isinstance(message, AIMessage) and not message.tool_calls:
            content = message.content
            if isinstance(content, list):
                content = "".join(part.get("text", "") for part in content if isinstance(part, dict))
            text = THINKING.sub("", str(content)).strip()
            if text:
                return text
    return ""
