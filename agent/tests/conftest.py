"""Shared fixtures. Integration tests need ClickHouse with the rental demo loaded (the stack's
`clickhouse` and `seed` services) and are skipped when it can't be reached."""

from __future__ import annotations

from typing import Any, Iterator

import pytest
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.outputs import ChatGeneration, ChatResult

from agent.clickhouse import ClickHouse
from agent.config import Settings
from agent.db import Database
from agent.harness.errors import NovaError
from agent.skills import Skills


class ScriptedModel(BaseChatModel):
    """A chat model that replies with the messages it's given, in order: tool calls and all. It
    stands in for any provider, so the agents' loops can be tested without one."""

    replies: list[AIMessage]
    seen: list[list[BaseMessage]] = []

    @property
    def _llm_type(self) -> str:
        return "scripted"

    def bind_tools(self, tools: Any, **kwargs: Any) -> "ScriptedModel":
        return self

    def _generate(self, messages: list[BaseMessage], stop: Any = None, run_manager: Any = None, **kwargs: Any) -> ChatResult:
        self.seen.append(list(messages))
        reply = self.replies.pop(0) if self.replies else AIMessage("done")
        return ChatResult(generations=[ChatGeneration(message=reply)])


def call(tool: str, **args: Any) -> AIMessage:
    return AIMessage("", tool_calls=[{"name": tool, "args": args, "id": f"{tool}-{id(args)}"}])


@pytest.fixture(scope="session")
def clickhouse() -> Iterator[ClickHouse]:
    client = ClickHouse(Settings())
    try:
        databases = [d["database"] for d in client.databases()]
    except NovaError as error:
        pytest.skip(f"ClickHouse isn't reachable: {error.message}")
    if "rental" not in databases:
        pytest.skip("the rental demo isn't loaded")
    yield client
    client.close()


@pytest.fixture
def settings(tmp_path) -> Settings:
    return Settings(nova_db_path=str(tmp_path / "nova.db"), nova_skills_dir=str(tmp_path / "skills"),
                    model_provider="ollama")


@pytest.fixture
def db(settings) -> Database:
    return Database(settings.nova_db_path)


@pytest.fixture
def skills(settings, db, clickhouse) -> Skills:
    return Skills(settings.nova_skills_dir, db, clickhouse)


RENTAL_SKILL = """# Rental

## Metrics
### Revenue
```sql
SELECT sum(total_cents) / 100 AS revenue FROM rental.invoices WHERE status != 'void'
```
"""
