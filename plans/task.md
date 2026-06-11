# smart-search — Task Checklist

`[]` = not done · `[x]` = done.
**Convention:** when a task is ticked, append `— <short note>` on that line saying what was done / anything important.
See `00-overview.md`, `01-database-schema.md`, `02-design.md` for detail.

## Planning & design
- [x] Explore working dir + sibling projects — `smart-search/` was empty; siblings are Go/Next.js/Python+Ollama; no existing MCP to reuse
- [x] Map DB schema + verify ground-truth facts (live, read-only) — 23 tables; `embedding` is `float8[512]` 100% populated; `subject_id` all NULL; no YELLOW color; `top_r` is TEXT; read-only txn + statement_timeout confirmed
- [x] Confirm decisions: Python FastMCP · hybrid tools + guarded SQL · host-LLM NL · app-level guards — chosen via AskUserQuestion
- [x] Write design docs (00-overview, 01-database-schema, 02-design) — in `plans/`
- [x] Drop `ask()`/Ollama — NL is now host-LLM only; removed `httpx` dep + `OLLAMA_*` config from plan + docs + memory
- [x] Add Docker to the plan — Dockerfile task below + Deployment section in `02-design.md`
- [x] Refresh this task.md — added tick-note convention + Docker tasks

## Setup  (blocked on your go-ahead + venv permission)
- [] Get explicit permission to create the Python venv
- [] Scaffold project: `pyproject.toml`, `.env.example`, `.gitignore`, `.dockerignore`, `README.md`, `src/smart_search/`
- [] Create venv + `pip install -e .`
- [] `Dockerfile` — `python:3.11-slim`, install the package, stdio entrypoint (`python -m smart_search.server`); DB reachable via `host.docker.internal` (Mac) / `--network host` (Linux)

## Core modules
- [] `config.py` — load `.env` → frozen `Settings` (+ validation)
- [] `db.py` — psycopg3 read-only pool + `guarded_query()` + row serializer (UTC→Bangkok)
- [] `guard.py` — SQL allowlist (single-stmt, SELECT/WITH-only, keyword reject) + LIMIT wrap
- [] `catalog.py` — `describe_schema()` text + data-reality notes (+ `schema://catalog` resource)
- [] `mappings.py` — color enum (TH/EN) + RGB fallback; camera alias map; `resolve_camera()`
- [] `time_utils.py` — Bangkok↔UTC; Thai time phrases/clock → hour ranges; relative dates
- [] `queries.py` — `list_cameras`, `search_detections`, `find_loitering`, `get_detection`
- [] `embeddings.py` — numpy cosine; `find_similar_faces`, `find_recurring_faces`
- [] `server.py` — FastMCP app, `@mcp.tool` wiring, `main()` (stdio)

## Verification
- [] Start server / `mcp dev` inspector
- [] `list_cameras` → 2 cameras with counts (1069 / 772)
- [] `search_detections`: male + orange top, 26 May morning → rows + coverage note
- [] Yellow shirt → RGB fallback + "no YELLOW; approximate" note
- [] `find_loitering(camera=1)` → busiest Bangkok windows
- [] `get_detection(1)` → `find_similar_faces(1, 0.6)` → cosine matches
- [] Guards: `SELECT count(*)`→1841 · `SELECT *` auto-capped · `DELETE` rejected
- [] `docker build` + `docker run -i --rm` smoke test (DB via `host.docker.internal`)
- [] Register MCP with a client (`claude mcp add smart-search -- …`, or dockerized: `command: docker`)

## Deferred / out of scope
- [] (deferred) `ask()` embedded-Ollama NL endpoint — dropped from v1; host LLM does NL instead
- [] (out of scope) watchlist face matching — `subject_watchlist.embedding` is empty
