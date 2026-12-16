# Nova Lite

A light GenAI BI app on ClickHouse. Point it at your ClickHouse databases, let it learn each one
into a short markdown **skill**, then ask questions in a chat, explore in SQL workbooks, or have the
agent build a dashboard from a sentence. It runs with hosted models or a local one through Ollama.

> This is the `clickhouse-lite` branch: a much lighter Nova. There's no Trino, no Cube, no
> metadata Postgres and no sign-in, so keep it on a trusted network. See `docs/DECISIONS.md` (L-001 onwards)
> for what changed and why.

## Quickstart

You need Docker with Compose, `make` and `openssl`.

```sh
make up
```

The first run generates secrets into `.env`, builds the images and loads the demo data into
ClickHouse (about five minutes). The demo is a multi-tenant vehicle rental platform with five years
of production-like data, 11 million rows with the mess real databases have: see
`infra/seed/README.md`.

| Service | URL |
|---|---|
| **Nova** | http://localhost:13000 |
| API | http://localhost:18000/docs |
| ClickHouse | http://localhost:18123/play (user `nova_ro`, password `CLICKHOUSE_RO_PASSWORD` in `.env`) |

Then open **Sources**, press **Learn** on `rental`, and ask something on **Home**.

## Choosing a model

Set these in `.env` and run `make up` again.

| Provider | Settings |
|---|---|
| Claude (default) | `MODEL_PROVIDER=anthropic`, `MODEL_NAME=claude-opus-5-5`, `ANTHROPIC_API_KEY` |
| OpenAI | `MODEL_PROVIDER=openai`, `MODEL_NAME`, `OPENAI_API_KEY` |
| Local, through Ollama | `MODEL_PROVIDER=ollama`, `MODEL_NAME` from `ollama list` (a model that supports tools), `OLLAMA_NUM_CTX` |

Everything works with a local model: learning a source needs no tool calling, and the agents' tools
are small and forgiving. Quality follows model size, though: a 0.6B model learns a source and
answers simple questions, but its skills are thin. Use a 7–8B model or larger for skills worth
keeping, and edit the skill where it's wrong.

## How it works

| Piece | What it does | Where |
|---|---|---|
| ClickHouse | Holds the data. Each database is a source. Nova queries as `nova_ro`, which the server keeps read-only, with time and size limits | `infra/clickhouse/` |
| Learning | Profiles every table with SQL, has the model write `SKILL.md`, runs every SQL block in it and sends failures back to fix | `agent/learn.py` |
| Skills | Markdown per database: tables, joins, metric SQL, pitfalls. Edit them in **Sources → Skill** | `skills/<database>/SKILL.md` |
| Chat | Reads the skill, writes SQL, and answers with a chart and a few sentences | `agent/chat_agent.py` |
| Dashboards | Same tools plus chart building; you watch each chart appear as it's made | `agent/dashboard_agent.py` |
| Workbooks | Write SQL by hand, chart the result, ask AI to change it, add it to a dashboard | `ui/src/app/workbooks/` |
| API | FastAPI; Nova's own data in one SQLite file | `agent/api/`, `agent/db.py` |
| UI | Next.js | `ui/` |

The HTTP API is described in `docs/API.md`.

## Your own data

Create a database in ClickHouse and load your tables; it shows up in **Sources** with a **Learn**
button. `nova_ro` can read every database, so keep anything Nova shouldn't see on another server,
or narrow the grants in `infra/clickhouse/users.d/nova.xml`. Databases whose names start with `_`
are hidden.

## Commands

`make help` lists them all. From the command line:

```sh
make learn DB=rental
make ask PROMPT="How many rentals did we have last month?"
make build PROMPT="Revenue and rentals by month for the last year"
make test
```

## Layout

| Path | Contents |
|---|---|
| `infra/` | Compose stack, ClickHouse config, demo data |
| `agent/` | FastAPI app, agents, tools and harness |
| `skills/` | Learned skills, one folder per database |
| `ui/` | Next.js app |
| `docs/` | API, decisions, versions and runbook |
