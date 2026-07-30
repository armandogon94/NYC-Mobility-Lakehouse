# Ports: `26-nyc-mobility-lakehouse`

Placeholder/convention values. The authoritative portfolio-wide scheme is `../../PORT-ALLOCATION.md`;
this file is the per-repo copy that ships with the code. Real deployment values, if there ever are
any, go in a gitignored `ops/ports.local.md`, never here.

This repo runs **simultaneously** with other repos on one machine. A collision means a container
fails to bind and an agent wastes a debugging cycle on a non-bug.

## Assigned

| Service | Port | Env var | Notes |
|---|---|---|---|
| Dashboard (Streamlit) | `3260` | `DASHBOARD_PORT` | the read path; three tabs = the three business questions |
| Dagster webserver | `3261` | `DAGSTER_PORT` | **`dagster dev` defaults to `3000`, which is forbidden; always pass `-p 3261`** |
| Backend API | `8260` | `API_PORT` | **reserved, currently unused.** No HTTP API is planned; do not invent one |
| PostgreSQL | `5426` | `POSTGRES_PORT` | **reserved and deliberately unused.** DuckDB is the engine; there is no Postgres service |
| Redis | n/a | n/a | none |
| DuckDB UI | `9260` | `DUCKDB_UI_PORT` | **reserved, currently unused.** No target launches it |
| dbt docs serve | `9261` | `DBT_DOCS_PORT` | `dbt docs serve` defaults to `8080`; pass `--port 9261` |

Scheme for project number `NN = 26`: frontend `3NN0…3NN9` · API `8NN0…8NN9` · Postgres `54NN` ·
Redis `63NN` · extras `9NN0…9NN9`.

## Never bind

| Port | Why |
|---|---|
| `5000`, `7000` | macOS **AirPlay Receiver**. A container appears to start, then is unreachable. |
| `11434` | **Ollama** runs locally. |
| `5432`, `6379` | Default Postgres/Redis; collide with any local install and with every lazy repo. |
| `3000` | Default for Dagster's webserver, Next.js, Grafana. **Dagster must be started with `-p 3261`.** |
| `8000`, `8080` | Default for uvicorn/FastAPI and for `dbt docs serve`. |
| `4213` | DuckDB UI default, unused here. |
| `80`, `443` | Reserved for a local reverse proxy. |

## Rules

1. Every port is an overridable env var with a default, declared in `.env.example`:
   ```bash
   DASHBOARD_PORT=${DASHBOARD_PORT:-3260}
   DAGSTER_PORT=${DAGSTER_PORT:-3261}
   DUCKDB_UI_PORT=${DUCKDB_UI_PORT:-9260}
   DBT_DOCS_PORT=${DBT_DOCS_PORT:-9261}
   ```
2. Use exactly these values in `docker-compose.yml`, `.env.example`, and the README quickstart.
3. Before declaring any slice done, confirm nothing else is bound:
   ```bash
   lsof -nP -iTCP:3260 -sTCP:LISTEN
   lsof -nP -iTCP:3261 -sTCP:LISTEN
   lsof -nP -iTCP:9260 -sTCP:LISTEN
   lsof -nP -iTCP:9261 -sTCP:LISTEN
   ```
4. If a service needs a port not listed here, take the next free one in this repo's `326x` / `926x`
   block and record it both in this file and in `../../PORT-ALLOCATION.md`.
