# Runbook

## Requirements

Docker with Compose, `make` and `openssl`. For a local model, [Ollama](https://ollama.com) running
on the same machine, with a model that supports tools.

## Common commands

| Command | What it does |
|---|---|
| `make up` | Build and start everything, load the demo data once, wait until healthy |
| `make down` / `make reset` | Stop, keeping data / stop and delete all data |
| `make logs s=agent` | Follow one service's logs |
| `make seed` | Reload the demo data from scratch |
| `make learn DB=rental` | Learn a database from the command line |
| `make build PROMPT="..."` | Build a dashboard from the command line |
| `make ask PROMPT="..."` | Ask a question from the command line |
| `make test` | Run the tests in a container against the running stack |

Without `make` (Windows): `sh infra/scripts/init-env.sh` once, then `docker compose up -d --build --wait`.

## Where things are

| What | Where |
|---|---|
| Analytics data | ClickHouse, volume `nova_clickhouse`; query it at http://localhost:18123/play as `nova_ro` |
| Nova's own data (runs, dashboards, workbooks) | SQLite at `/app/data/nova.db` in the `agent` container, volume `nova_nova-data` |
| Skills | `skills/<database>/SKILL.md` in the repo, mounted into the `agent` container |

## Troubleshooting

**The agent can't reach Ollama.** The containers reach the host as `host.docker.internal`. Check
`OLLAMA_BASE_URL` in `.env`, and that `ollama list` shows `MODEL_NAME`. On Linux, Ollama has to
listen beyond localhost: `OLLAMA_HOST=0.0.0.0 ollama serve`.

**Answers are wrong or vague with a local model.** Small models write thin skills and simple SQL.
Open the source's skill in **Sources**, fix or add metric definitions, and save: the agents use the
edited skill from then on. A 7–8B model or larger works much better than a 1B one.

**A query is refused.** Nova runs only single SELECT statements, without SETTINGS or FORMAT, and
ClickHouse stops a query after 60 seconds or 2 billion rows read. Aggregate more.

**A source is stuck on "learning".** Learning doesn't survive a restart; it's marked failed when
the API starts, and can be started again.
