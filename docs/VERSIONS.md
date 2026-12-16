# Versions

Exact versions Nova Lite is pinned to. The versions and behaviour below were checked on 2026-12-16
against the running images and installed packages.

## Images

| Component | Version | Notes |
|---|---|---|
| ClickHouse | `clickhouse/clickhouse-server:25.8` | An LTS release (25.8.33.6 when checked). |
| Python | `python:3.13-slim` | The API and the seed job. |
| Node | from `ui/Dockerfile` | The UI. |

## Python

`agent/requirements.txt` holds the direct pins, and `agent/requirements.lock` the full resolved tree
that the image installs. Run `make lock` after changing the first.

| Package | Version | Used by |
|---|---|---|
| clickhouse-connect | 1.14.0 | agent, seed |
| fastapi | 0.162.0 | agent |
| langchain | 1.4.8 | agent |
| langchain-anthropic | 1.7.9 | agent |
| langchain-ollama | 1.2.0 | agent |
| langchain-openai | 1.7.3 | agent |
| langgraph | 1.2.19 | agent |
| pydantic | 2.14.2 | agent |
| pydantic-settings | 2.16.2 | agent |
| python-json-logger | 4.2.0 | agent |
| sse-starlette | 3.6.0 | agent |
| uvicorn | 0.54.0 | agent |
| pytest | 9.2.0 | tests |

## JavaScript (pinned in `ui/package.json`)

| Package | Version |
|---|---|
| next | 16.4.5 |
| react | 19.3.1 |
| tailwindcss | 4.3.4 |
| typescript | 7.0.2 |
| echarts | 6.1.0 |

## ClickHouse behaviour that shaped the design

- A user defined in `users.d` XML can take `<password from_env="…"/>` and `<grants><query>` entries,
  so the read-only user needs no SQL at startup.
- `readonly=2` refuses writes and DDL but lets a query change settings, within the profile's
  `<constraints>`. A constraint is enforced on a query's own SETTINGS clause, but not on one inside a
  subquery, so Nova refuses SETTINGS outright (DECISIONS.md, L-003).
- Without a grant on `URL`, `FILE` or `REMOTE` sources, `url()`, `file()` and `remote()` fail with
  code 497 (not enough privileges).
- The `Date` type covers 1970 to 2149; dates of birth need `Date32`.
- clickhouse-connect's client isn't thread-safe, so Nova keeps one per thread.
