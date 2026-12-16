"""Skills: one markdown file per ClickHouse database, `<skills_dir>/<database>/SKILL.md`.

A skill is what the agents know about a database: its tables, how they join, how each metric is
calculated in ClickHouse SQL, and the traps that make a number wrong. The model writes the first
version (agent/learn.py); a person can edit it, and the agents use whatever is saved. It replaces
a semantic layer: there's nothing else between the agents and the data.
"""

from __future__ import annotations

import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from agent.clickhouse import ClickHouse
from agent.db import Database
from agent.harness.errors import InvalidRequest, NotFound

SKILL_FILE = "SKILL.md"
NAME = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.-]{0,62}$")
MAX_SKILL_CHARS = 60_000


def check_name(database: str) -> str:
    if not NAME.match(database) or ".." in database:
        raise InvalidRequest(f"{database!r} isn't a database name Nova can use")
    return database


class Skills:
    def __init__(self, root: str, db: Database, clickhouse: ClickHouse) -> None:
        self.root = Path(root)
        self.db = db
        self.clickhouse = clickhouse

    def path(self, database: str) -> Path:
        return self.root / check_name(database) / SKILL_FILE

    def read(self, database: str) -> str | None:
        path = self.path(database)
        return path.read_text(encoding="utf-8") if path.exists() else None

    def write(self, database: str, markdown: str, *, edited: bool) -> None:
        if len(markdown) > MAX_SKILL_CHARS:
            raise InvalidRequest(f"a skill is at most {MAX_SKILL_CHARS:,} characters")
        path = self.path(database)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(markdown.strip() + "\n", encoding="utf-8")
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        self.db.run("""INSERT INTO sources (database, status, learned_at, edited) VALUES (?, 'ready', ?, ?)
                       ON CONFLICT (database) DO UPDATE SET status = 'ready', error = NULL,
                         learned_at = CASE WHEN excluded.edited THEN sources.learned_at ELSE excluded.learned_at END,
                         edited = excluded.edited""", (database, now, int(edited)))

    def set_status(self, database: str, status: str, error: str | None = None) -> None:
        self.db.run("""INSERT INTO sources (database, status, error) VALUES (?, ?, ?)
                       ON CONFLICT (database) DO UPDATE SET status = excluded.status, error = excluded.error""",
                    (check_name(database), status, error))

    def sources(self) -> list[dict[str, Any]]:
        """Every database in ClickHouse, with what Nova knows about it."""
        known = {row["database"]: row for row in self.db.all("SELECT * FROM sources")}
        result = []
        for item in self.clickhouse.databases():
            name = item["database"]
            row = known.get(name, {})
            has_skill = self.path(name).exists() if NAME.match(name) else False
            status = row.get("status") or ("ready" if has_skill else "new")
            if status == "ready" and not has_skill:
                status = "new"
            result.append({"slug": name, "database": name, "display_name": display_name(name, item.get("comment")),
                           "status": status, "tables": item["tables"], "error": row.get("error"),
                           "skill_updated_at": self._modified(name) if has_skill else None,
                           "edited": bool(row.get("edited")), "has_skill": has_skill})
        return result

    def ready(self) -> list[dict[str, Any]]:
        """The sources the agents can use: every one with a skill. While a source is relearned, or if
        relearning fails, its last skill stays in use until a new one replaces it."""
        return [source for source in self.sources() if source["has_skill"]]

    def detail(self, database: str) -> dict[str, Any]:
        markdown = self.read(database)
        if markdown is None:
            raise NotFound(f"{database} hasn't been learned yet")
        row = self.db.one("SELECT edited FROM sources WHERE database = ?", (database,)) or {}
        tables = [{"name": t["name"], "rows": t["rows"]} for t in self.clickhouse.tables(database)]
        return {"slug": database, "database": database, "markdown": markdown, "updated_at": self._modified(database),
                "edited": bool(row.get("edited")), "tables": tables}

    def _modified(self, database: str) -> str:
        stamp = self.path(database).stat().st_mtime
        return datetime.fromtimestamp(stamp, timezone.utc).isoformat(timespec="seconds")

    def mark_abandoned(self) -> None:
        """Learning dies with its process; it can be started again."""
        self.db.run("UPDATE sources SET status = 'failed', error = 'Nova restarted while learning this; learn it again' "
                    "WHERE status = 'learning'")


def display_name(database: str, comment: str | None) -> str:
    if comment:
        return comment.split(":")[0].strip()[:80]
    return database.replace("_", " ").title()


def describe_sources(sources: list[dict[str, Any]]) -> str:
    """The sources an agent can use, for the start of its first message."""
    if not sources:
        return "(none)"
    return "\n".join(f"- {source['database']}: {source['display_name']}" for source in sources)
