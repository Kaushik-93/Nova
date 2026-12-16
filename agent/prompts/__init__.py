"""System prompts, one markdown file each."""

from functools import lru_cache
from pathlib import Path

HERE = Path(__file__).parent


@lru_cache
def load_prompt(name: str) -> str:
    return (HERE / f"{name}.md").read_text(encoding="utf-8").strip()
