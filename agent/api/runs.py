"""Runs in the background, with every step saved as it happens. The API reads steps from SQLite, so
a browser that refreshes or reconnects loses nothing."""

from __future__ import annotations

import logging
import uuid
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Callable

from agent.db import Database, NOW, dumps, loads
from agent.harness.errors import InvalidRequest, NotFound

logger = logging.getLogger(__name__)

RUNNING = "running"
INTERRUPTED = "interrupted"
FAILED = "failed"
# A runner gets run_id, thread_id, sink and its options, and returns a pydantic result with a status.
Runner = Callable[..., Any]


class RunManager:
    def __init__(self, db: Database, *, runners: dict[str, Runner], workers: int = 2, chat_workers: int = 3) -> None:
        self._db = db
        self._runners = runners
        # Questions get their own workers, so nobody waits behind a dashboard being built.
        self._executor = ThreadPoolExecutor(max_workers=workers, thread_name_prefix="nova-run")
        self._chat_executor = ThreadPoolExecutor(max_workers=chat_workers, thread_name_prefix="nova-chat")

    def close(self) -> None:
        self._executor.shutdown(wait=False, cancel_futures=True)
        self._chat_executor.shutdown(wait=False, cancel_futures=True)

    def mark_abandoned(self) -> None:
        """A run can't survive its process."""
        self._db.run(f"UPDATE runs SET status = ?, finished_at = {NOW} WHERE status = ?", (INTERRUPTED, RUNNING))

    def start(self, kind: str, prompt: str, *, thread_id: str | None = None, **options: Any) -> dict[str, str]:
        if kind not in self._runners:
            raise InvalidRequest(f"no runner for {kind}")
        if not prompt.strip():
            raise InvalidRequest("ask something first")
        run_id = f"run-{uuid.uuid4().hex[:12]}"
        thread = thread_id or f"{kind}-{uuid.uuid4().hex[:12]}"
        self._db.run("INSERT INTO runs (run_id, thread_id, kind, prompt, status) VALUES (?, ?, ?, ?, ?)",
                     (run_id, thread, kind, prompt, RUNNING))
        executor = self._chat_executor if kind in ("chat", "workbook") else self._executor
        executor.submit(self._execute, run_id, thread, kind, prompt, options)
        return {"run_id": run_id, "thread_id": thread}

    def record(self, run_id: str, event: dict[str, Any]) -> None:
        self._db.run("INSERT INTO run_events (run_id, event) VALUES (?, ?)", (run_id, dumps(event)))

    def _execute(self, run_id: str, thread_id: str, kind: str, prompt: str, options: dict[str, Any]) -> None:
        try:
            result = self._runners[kind](run_id=run_id, thread_id=thread_id, prompt=prompt,
                                         sink=lambda event: self.record(run_id, event), **options)
            stored = result.model_dump(mode="json") if hasattr(result, "model_dump") else dict(result)
            status = str(stored.get("status") or "finished")
        except Exception as error:  # a run must never die silently: the UI is waiting on it
            logger.exception("run crashed", extra={"run_id": run_id})
            status, stored = FAILED, {"status": FAILED,
                                      "error": getattr(error, "message", "something went wrong; see the server logs")}
        self._db.run(f"UPDATE runs SET status = ?, result = ?, finished_at = {NOW} WHERE run_id = ?",
                     (status, dumps(stored), run_id))

    def get(self, run_id: str) -> dict[str, Any]:
        row = self._db.one(
            """SELECT run_id, thread_id, kind, prompt, status, started_at, finished_at, result,
                      (julianday(COALESCE(finished_at, strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))) - julianday(started_at))
                        * 86400.0 AS wall_seconds
               FROM runs WHERE run_id = ?""", (run_id,))
        if row is None:
            raise NotFound(f"no run {run_id}")
        return {**row, "result": loads(row["result"]) or {}, "wall_seconds": round(row["wall_seconds"] or 0, 1)}

    def list(self, *, thread_id: str | None = None, kind: str = "dashboard", limit: int = 30) -> list[dict[str, Any]]:
        conditions, values = ["kind = ?"], [kind]
        if thread_id:
            conditions.append("thread_id = ?")
            values.append(thread_id)
        rows = self._db.all(f"""SELECT run_id, thread_id, prompt, status, started_at, finished_at, result FROM runs
                                WHERE {' AND '.join(conditions)} ORDER BY started_at DESC LIMIT ?""", (*values, limit))
        listed = []
        for row in rows:
            result = loads(row.pop("result")) or {}
            listed.append({**row, "title": result.get("title"), "summary": result.get("summary")})
        return listed

    def chats(self, *, limit: int = 30) -> list[dict[str, Any]]:
        """Conversations, most recent first, each titled by its first question."""
        return self._db.all(
            """SELECT thread_id, (SELECT prompt FROM runs AS first WHERE first.thread_id = runs.thread_id
                                  ORDER BY started_at LIMIT 1) AS title,
                      count(*) AS turns, max(started_at) AS updated_at
               FROM runs WHERE kind = 'chat' GROUP BY thread_id ORDER BY max(started_at) DESC LIMIT ?""", (limit,))

    def turns(self, thread_id: str) -> list[dict[str, Any]]:
        rows = self._db.all("""SELECT run_id, prompt, status, started_at, finished_at, result FROM runs
                               WHERE kind IN ('chat', 'workbook') AND thread_id = ? ORDER BY started_at""", (thread_id,))
        return [{**row, "result": loads(row["result"])} for row in rows]

    def events(self, run_id: str, *, after: int = 0) -> list[dict[str, Any]]:
        rows = self._db.all("SELECT id, at, event FROM run_events WHERE run_id = ? AND id > ? ORDER BY id",
                            (run_id, after))
        return [{**loads(row["event"]), "id": row["id"], "at": row["at"]} for row in rows]
