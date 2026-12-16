"""Nova from the command line.

    python -m agent.cli learn rental
    python -m agent.cli build "Revenue by month for the last year" [--thread NAME]
    python -m agent.cli ask "How many customers are there?"

Uses the same settings as the API, so run it where the API runs (`make learn`, `make build`).
"""

from __future__ import annotations

import argparse
import json
import uuid

from agent.chat_agent import run_chat
from agent.clickhouse import ClickHouse
from agent.config import get_settings
from agent.dashboard_agent import run_dashboard
from agent.db import Database
from agent.learn import learn_source
from agent.llm import build_model
from agent.skills import Skills


def show(event: dict) -> None:
    kind = event.get("event")
    if kind == "tool_start":
        print(f"  {event.get('tool')}: {event.get('detail', '')[:100]}", flush=True)
    elif kind in ("learn_step", "profile_table", "chart_ready"):
        print(f"  {kind}: {event.get('step') or event.get('table') or event.get('title')}", flush=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("learn").add_argument("database")
    build = commands.add_parser("build")
    build.add_argument("prompt")
    build.add_argument("--thread", default="")
    commands.add_parser("ask").add_argument("prompt")
    args = parser.parse_args()

    settings = get_settings()
    db, clickhouse = Database(settings.nova_db_path), ClickHouse(settings)
    skills, model = Skills(settings.nova_skills_dir, db, clickhouse), build_model(settings)
    common = {"settings": settings, "db": db, "clickhouse": clickhouse, "skills": skills, "model": model,
              "run_id": f"cli-{uuid.uuid4().hex[:8]}", "sink": show}
    if args.command == "learn":
        result = learn_source(database=args.database, skills=skills, clickhouse=clickhouse, model=model, emit=show)
    elif args.command == "build":
        result = run_dashboard(**common, thread_id=args.thread or f"cli-{uuid.uuid4().hex[:8]}", prompt=args.prompt)
    else:
        result = run_chat(**common, thread_id=f"cli-{uuid.uuid4().hex[:8]}", prompt=args.prompt)
    print(json.dumps(result if isinstance(result, dict) else result.model_dump(mode="json"), indent=1))


if __name__ == "__main__":
    main()
