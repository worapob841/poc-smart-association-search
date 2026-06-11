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

## Setup
- [x] git init + feature branch + initial commit — branch `feat/smart-search-mcp`, commit `2f2194c`; `.env` gitignored
- [x] Scaffold project: `pyproject.toml`, `.env.example`, `.env`, `.gitignore`, `.dockerignore`, `README.md`, `src/smart_search/` — package layout in place; all modules `py_compile`-clean
- [x] `Dockerfile` — `python:3.11-slim`, `pip install .`, stdio entrypoint; `.dockerignore` added; DB via `host.docker.internal` (Mac) / `--network host` (Linux)
- [x] Get explicit permission to create the Python venv — approved: venv + pip
- [x] Create venv + `pip install -e .` — `.venv` (Python 3.13.9); installed mcp 1.27.2, psycopg 3.3.4, numpy 2.4.6

## Core modules
- [x] `config.py` — frozen `Settings` from `.env` via python-dotenv (+ tz/max_rows validation)
- [x] `db.py` — psycopg3 read-only pool (session `default_transaction_read_only`, `statement_timeout`, TZ=Asia/Bangkok) + `run_raw`/`guarded_query` + serializer; raw SQL sent verbatim so literal `%` is safe
- [x] `guard.py` — single-stmt + SELECT/WITH allowlist + keyword reject (literals stripped first) + forced LIMIT wrap
- [x] `catalog.py` — `describe_schema()` dict + data-reality notes (+ `schema://catalog` resource)
- [x] `mappings.py` — TH/EN color→enum + RGB fallback (yellow/purple/brown); camera alias `resolve_camera()`
- [x] `time_utils.py` — `to_bangkok()` parses local datetime/date → Bangkok-aware (NL phrasing handled by host LLM)
- [x] `queries.py` — `list_cameras`, `search_detections` (enum + RGB-fallback branch), `find_loitering`, `get_detection`, `run_sql`
- [x] `embeddings.py` — numpy cosine; `find_similar_faces`, `find_recurring_faces` (greedy clustering)
- [x] `server.py` — FastMCP app, 8 `@mcp.tool`s + schema resource, `main()` (stdio)

Two harness scripts added: `scripts/smoke_test.py` (calls functions directly) and `scripts/mcp_client_check.py` (full MCP client over stdio).
- [x] Start server over stdio — MCP `initialize` + `tools/list` OK via client SDK; all 8 tools registered
- [x] `list_cameras` → cam1 `gunnolab-test` 1069 (active), cam2 `gunnolab-ui-test` 772 (inactive); times render `+07:00`
- [x] `search_detections`: male + orange top, 26 May → detection 206 (ORANGE, male, age 30) + ~31% coverage note; Thai "ส้ม"→ORANGE
- [x] Yellow shirt → RGB fallback: 3 nearest-by-RGB rows + "no stored color matches" note
- [x] `find_loitering(camera=1, 26 May)` → 38 buckets, busiest 08:30 = 67 detections
- [x] `get_detection(1)` + `find_similar_faces` → cosine validated (id1 nearest 0.54 → 0 at 0.6 is real; `find_recurring_faces` found 58 clusters ≥0.7)
- [x] Guards: count→1841 · `SELECT *` auto-capped at MAX_ROWS · `DELETE`/multi-stmt rejected · `action='DELETE'` literal allowed (literal-strip works)
- [x] `docker build` + container smoke test — image `smart-search:latest` built; ran as MCP server, 8 tools listed, `list_cameras` reached host DB via `host.docker.internal`
- [] Register MCP with a client — **your call**: run `claude mcp add` (venv or docker variant in README) at your preferred scope

## Deferred / out of scope
- [] (deferred) `ask()` embedded-Ollama NL endpoint — dropped from v1; host LLM does NL instead
- [] (out of scope) watchlist face matching — `subject_watchlist.embedding` is empty
