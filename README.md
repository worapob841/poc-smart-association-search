# smart-search

A **read-only MCP server** that lets an LLM answer natural-language questions (Thai + English)
about a face / video-analytics PostgreSQL database (`face_platform_test_db`) — attribute search,
loitering / recurrence patterns, and embedding-based "same person" lookup.

Natural-language understanding is done by the **MCP host LLM** (e.g. Claude): it reads the question
and calls these deterministic, read-only tools. The server contains no LLM.

See [`plans/`](./plans) for the full design (`00-overview`, `01-database-schema`, `02-design`, `task.md`).

## Tools

| Tool | Purpose |
|---|---|
| `describe_schema` | Schema reference + data-reality notes (call first) |
| `list_cameras` | Cameras with detection counts and first/last-seen (Bangkok) |
| `search_detections` | Filter detections by attributes / time / camera (Thai/EN colors; yellow→RGB fallback) |
| `find_loitering` | Busy time-buckets per camera (loitering/crowding proxy) |
| `find_similar_faces` | Detections similar to a given one (heuristic "same person") |
| `find_recurring_faces` | Cluster similar faces in a window (recurring-person pattern) |
| `get_detection` | Full detail for one detection |
| `run_sql` | Guarded raw read-only `SELECT`/`WITH` escape hatch |

## Read-only safety (app-level)

1. Connections open with `default_transaction_read_only=on`, a `statement_timeout`, and session TZ `Asia/Bangkok`.
2. `run_sql` allows only a single `SELECT`/`WITH` statement — comments, multiple statements, and DML/DDL keywords are rejected.
3. All results are capped at `MAX_ROWS`.

## Setup

```bash
cp .env.example .env        # fill DB_PASSWORD
python -m venv .venv
.venv/bin/pip install -e .
```

## Run

```bash
.venv/bin/smart-search                          # stdio
.venv/bin/mcp dev src/smart_search/server.py    # MCP Inspector (dev)
```

Register with Claude (pass DB env explicitly so it doesn't depend on the launch directory finding `.env`):

```bash
claude mcp add smart-search \
  -e DB_HOST=localhost -e DB_PORT=5432 -e DB_NAME=face_platform_test_db \
  -e DB_USER=face_platform_test -e DB_PASSWORD=YOUR_PASSWORD -e APP_TZ=Asia/Bangkok \
  -- /ABS/PATH/.venv/bin/python -m smart_search.server
```

## Docker

```bash
docker build -t smart-search .
# macOS/Windows: reach host Postgres via host.docker.internal
docker run -i --rm --env-file .env -e DB_HOST=host.docker.internal smart-search
# Linux: docker run -i --rm --env-file .env --network host smart-search
```

Register the dockerized server:

```bash
claude mcp add smart-search -- \
  docker run -i --rm --env-file /ABS/PATH/.env -e DB_HOST=host.docker.internal smart-search
```

## Configuration

See `.env.example`. Key vars: `DB_*`, `MAX_ROWS`, `STATEMENT_TIMEOUT_MS`, `APP_TZ`, `SIMILARITY_THRESHOLD`.
