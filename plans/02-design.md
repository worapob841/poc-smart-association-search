# Architecture & Implementation Design

Build-ready design for the `smart-search` read-only MCP server. See
[`01-database-schema.md`](./01-database-schema.md) for the schema/ground-truth this is built on.

## Project layout (`smart-search/`)

```
pyproject.toml            # deps + console entry point
.env.example              # documented env vars  (.env is gitignored, holds real creds)
.gitignore / .dockerignore
Dockerfile                # python:3.11-slim image, stdio entrypoint
README.md                 # run + MCP-register instructions
plans/                    # these design docs
src/smart_search/
  config.py        # load .env -> frozen Settings; the only module that reads env
  db.py            # psycopg3 pool (read-only conninfo) + guarded_query() + row serializer (UTC->Bangkok)
  guard.py         # pure SQL allowlist: single-stmt, SELECT/WITH-only, keyword reject, LIMIT wrap
  catalog.py       # schema catalog text for host LLM + describe_schema(); encodes data realities
  mappings.py      # color enum (TH/EN) + RGB fallback; camera alias map; resolve_camera()
  time_utils.py    # Bangkok<->UTC; Thai time phrases/clock -> hour ranges; relative dates
  queries.py       # structured builders: list_cameras, search_detections, find_loitering, get_detection
  embeddings.py    # numpy cosine: find_similar_faces, find_recurring_faces
  server.py        # FastMCP app, @mcp.tool wiring, main() (stdio)
```

Principle: one module per responsibility, no speculative abstractions. Every DB read funnels
through `db.guarded_query`.

## Dependencies (`pyproject.toml`)

```toml
[project]
name = "smart-search"
version = "0.1.0"
requires-python = ">=3.11"
dependencies = [
  "mcp[cli]>=1.2.0",       # FastMCP at mcp.server.fastmcp; [cli] adds `mcp dev/install`
  "psycopg[binary]>=3.1",  # psycopg v3 (binary wheel, no local libpq build)
  "psycopg-pool>=3.2",     # connection pool (separate package)
  "numpy>=1.26",           # cosine similarity
  "python-dotenv>=1.0",    # .env loading
]
[project.scripts]
smart-search = "smart_search.server:main"
[build-system]
requires = ["hatchling"]
build-backend = "hatchling.build"
[tool.hatch.build.targets.wheel]
packages = ["src/smart_search"]
```

> **venv:** do NOT create it without permission. After approval:
> `python -m venv .venv && .venv/bin/pip install -e .` (or `uv venv && uv pip install -e .`).

## Read-only guard — defense in depth (all three verified live)

**A · Server session (libpq options).** Pool conninfo forces read-only + timeout at the server:
```
options='-c default_transaction_read_only=on -c statement_timeout=<ms> -c idle_in_transaction_session_timeout=<4x>'
```
Any DML/DDL raises `ReadOnlySqlTransaction` even if it bypasses the app checks.

**B · App allowlist (`guard.validate_and_wrap(sql, max_rows)`), pure string logic:**
1. Strip trailing `;`/whitespace; **reject if any `;` remains** (single statement only).
2. Reject `--` and `/*` (no comment smuggling).
3. After stripping a leading `(`, allow only a leading **`SELECT`** or **`WITH`** (case-insensitive).
4. Word-boundary reject-list: `INSERT UPDATE DELETE DROP ALTER CREATE TRUNCATE GRANT REVOKE COPY MERGE CALL DO VACUUM ANALYZE REINDEX REFRESH LOCK SET RESET BEGIN COMMIT ROLLBACK SAVEPOINT` + dangerous fns `pg_read_file pg_ls_dir lo_import lo_export dblink pg_sleep`.
5. **Force a row cap** by wrapping: `SELECT * FROM ( <validated_sql> ) _capped LIMIT min(requested, MAX_ROWS)`.

**C · Execution (`db.guarded_query`):**
```python
def guarded_query(sql, params=None, max_rows=None):
    final = guard.validate_and_wrap(sql, max_rows or settings.max_rows)
    with POOL.connection() as conn:
        conn.row_factory = dict_row
        with conn.transaction():            # read-only (Layer A)
            rows = conn.execute(final, params or ()).fetchall()
    return serialize(rows)                  # tz -> Bangkok ISO, Decimal/list handling
```
Structured tools build **parameterized** SQL and call this same path, so cap/timeout/read-only
apply uniformly. `run_sql` uses the identical path.

## Tool catalog (FastMCP)

Inputs are Bangkok local; outputs are Bangkok ISO (`+07:00`). Detection time = `face_attribute.start_date`.
Canonical join:
```sql
FROM face_attribute fa
JOIN video v  ON v.id = fa.video_id
JOIN camera c ON c.id = v.camera_id
LEFT JOIN forensic_attribute fo ON fo.face_attribute_id = fa.id
LEFT JOIN body_attribute    b  ON b.face_attribute_id  = fa.id
```

| Tool | Signature | Returns / behavior |
|---|---|---|
| `describe_schema()` | — | Catalog text (tables, columns, **data realities**: color enum, `'-'`=unknown, `top_r` TEXT, ~31% gender/age, embedding `float8[512]`, detection-time column, UTC→Bangkok, NULL subject_id). Also MCP resource `schema://catalog`. |
| `list_cameras()` | — | id, title, description, is_active, group_name, detection_count, first/last seen (Bangkok). **The disambiguation answer** when a location phrase can't be resolved. |
| `search_detections(...)` | camera, start_local, end_local, gender, min_age, max_age, top_color, bottom_color, has_glasses, has_hat, has_mask, has_backpack, limit=50 | Parameterized join. Color word → enum (equality) **or** RGB-fallback branch (order by RGB distance + note) for out-of-enum words. Camera via `resolve_camera`. Reports attribute coverage. |
| `find_loitering(...)` | camera, start_local, end_local, bucket_minutes=10, min_count=5 | Density aggregation: bucket detections per camera, `HAVING count(*)>=min_count`, order by count. Busiest Bangkok windows = loitering proxy. |
| `find_recurring_faces(...)` | camera, start_local, end_local, similarity_threshold=0.6, min_occurrences=3 | Pull window embeddings, greedy cosine-cluster (numpy), keep clusters ≥ min_occurrences spanning >few min → recurring "same approximate person". Heuristic note. |
| `find_similar_faces(...)` | detection_id, similarity_threshold=0.6, limit=20, camera, start_local, end_local | Ref embedding → vectorized cosine over candidates → matches ≥ threshold (excl. self), with similarity + Bangkok time. "Same person across detections" approximation. |
| `get_detection(...)` | detection_id, include_embedding=False | Full single-detection join: bbox, prob, frame_index, forensic, colors+RGB, paths, camera, detected_at + clip start/end (Bangkok). |
| `run_sql(...)` | sql, max_rows=None | Guarded raw read-only SELECT/WITH → `{columns, rows, row_count, capped}`. Clear rejection messages. The flexible escape hatch the host LLM uses for novel questions the typed tools don't cover. |

### `search_detections` SQL sketches

Enum-color path (parameterized, NULL-tolerant predicates):
```sql
SELECT fa.id AS detection_id, c.title AS camera,
       fa.start_date AT TIME ZONE 'Asia/Bangkok' AS detected_at,
       fo.gender, fo.age, b.top_color, b.bottom_color,
       fo.is_glasses, fo.is_hat, fo.is_mask, fo.is_backpack,
       fa.prob, fa.face_path, b.body_path
FROM face_attribute fa
JOIN video v  ON v.id = fa.video_id
JOIN camera c ON c.id = v.camera_id
LEFT JOIN forensic_attribute fo ON fo.face_attribute_id = fa.id
LEFT JOIN body_attribute    b  ON b.face_attribute_id  = fa.id
WHERE (%(camera_id)s IS NULL OR c.id = %(camera_id)s)
  AND (%(start_utc)s IS NULL OR fa.start_date >= %(start_utc)s)
  AND (%(end_utc)s   IS NULL OR fa.start_date <  %(end_utc)s)
  AND (%(gender)s    IS NULL OR fo.gender = %(gender)s)
  AND (%(min_age)s   IS NULL OR fo.age >= %(min_age)s)
  AND (%(max_age)s   IS NULL OR fo.age <= %(max_age)s)
  AND (%(top_color)s IS NULL OR b.top_color = %(top_color)s)
  AND (%(bot_color)s IS NULL OR b.bottom_color = %(bot_color)s)
  AND (%(glasses)s   IS NULL OR fo.is_glasses = %(glasses)s)
ORDER BY fa.start_date DESC   -- LIMIT injected by guard
```

RGB-fallback path (e.g. yellow top) — note the cast + numeric guard for the TEXT `top_r`:
```sql
SELECT fa.id AS detection_id, c.title AS camera,
       fa.start_date AT TIME ZONE 'Asia/Bangkok' AS detected_at,
       b.top_color, b.top_r, b.top_g, b.top_b,
       sqrt( power(NULLIF(b.top_r,'-')::int - %(ref_r)s, 2)
           + power(b.top_g - %(ref_g)s, 2)
           + power(b.top_b - %(ref_b)s, 2) ) AS color_distance
FROM body_attribute b
JOIN face_attribute fa ON fa.id = b.face_attribute_id
JOIN video v  ON v.id = fa.video_id
JOIN camera c ON c.id = v.camera_id
WHERE b.top_color <> '-' AND b.top_r ~ '^-?[0-9]+$'
ORDER BY color_distance ASC
```
Attaches: *"No YELLOW in this dataset; showing closest by RGB distance to (255,255,0). Approximate — stored clothing RGB is dark/desaturated and channel order is uncertain."*

### `find_loitering` SQL sketch
```sql
SELECT c.title AS camera,
       to_timestamp(floor(extract(epoch FROM fa.start_date)/(%(bucket)s*60))*(%(bucket)s*60))
            AT TIME ZONE 'Asia/Bangkok' AS bucket_start,
       count(*) AS detections
FROM face_attribute fa
JOIN video v  ON v.id = fa.video_id
JOIN camera c ON c.id = v.camera_id
WHERE (%(camera_id)s IS NULL OR c.id = %(camera_id)s)
  AND (%(start_utc)s IS NULL OR fa.start_date >= %(start_utc)s)
  AND (%(end_utc)s   IS NULL OR fa.start_date <  %(end_utc)s)
GROUP BY c.title, 2
HAVING count(*) >= %(min_count)s
ORDER BY detections DESC
```

### Embedding similarity (`embeddings.py`)
```python
M = np.asarray(embeddings, dtype=np.float64)      # (N, 512)
M /= np.linalg.norm(M, axis=1, keepdims=True)
q = ref / np.linalg.norm(ref)
sims = M @ q                                       # cosine
```
Return candidates with `sim >= threshold`, exclude self, sort desc, cap at `limit`. Only 1,841
rows total, so a full scan is trivial; `find_recurring_faces` greedy-clusters within a window.

## Mappings (`mappings.py` / `time_utils.py`)

- `COLOR_WORD_TO_ENUM` (ดำ→BLACK, ส้ม→ORANGE, ฟ้า/น้ำเงิน→BLUE, เทา→GRAY, เขียว→GREEN, ชมพู→PINK, แดง→RED, ขาว→WHITE).
- `RGB_FALLBACK` (เหลือง/yellow→(255,255,0), ม่วง/purple→(128,0,128), น้ำตาล/brown→(139,69,19), …).
- `color_to_enum(word) → ("enum",X) | ("rgb",(r,g,b)) | ("unknown",None)`.
- `TIME_PHRASES` (เช้า 6–11, สาย 9–11, เที่ยง 11–13, บ่าย 13–16, เย็น 16–19, ค่ำ 19–22, กลางคืน 22–6).
- `parse_thai_clock`: "9 โมง"→9, "บ่าย 2"→14, "X ทุ่ม"→18+X, "เที่ยงคืน"→0. Plus `phrase_to_hour_range`, `bangkok_to_utc`, `utc_to_bangkok`, `resolve_relative_date("เมื่อวาน"/"yesterday")` — all anchored to `Settings.tz`. Combine date + hour-range → tz-aware UTC `[start, end)`.
- `CAMERA_ALIASES` seeded from live data (gunnolab/main/กล้อง 1→1, ui/demo/กล้อง 2→2). Location phrases like ประตูหน้า are intentionally absent → `resolve_camera` returns `None` → caller falls back to `list_cameras`. `resolve_camera(value)`: int id → exact title → alias (lowercased) → None.

## How NL works (no embedded model)

NL understanding is done entirely by the **MCP host LLM** (e.g. Claude). The flow:
1. The host reads the Thai/English question and consults `describe_schema()` (table/column reference + data-reality notes).
2. It picks a structured tool (`search_detections`, `find_loitering`, …) and calls it with parameters, **or** writes a `SELECT`/`WITH` for `run_sql` when the typed tools don't cover the question.
3. The server is a thin, deterministic layer: it validates inputs, resolves color/camera mappings and Bangkok↔UTC conversion, enforces the read-only guards, runs the query, and returns rows.

The server contains **no LLM and no Ollama**. All "intelligence" (intent → query) lives in the host; all execution, mapping, and timezone math live in the server.

## Config (`.env.example`)

```bash
DB_HOST=localhost
DB_PORT=5432
DB_NAME=face_platform_test_db
DB_USER=face_platform_test
DB_PASSWORD=changeme
DB_POOL_MAX=4

MAX_ROWS=200
STATEMENT_TIMEOUT_MS=5000

APP_TZ=Asia/Bangkok

SIMILARITY_THRESHOLD=0.6
EMBEDDING_DIM=512
```
`config.py` coerces types + validates (MAX_ROWS>0, tz parses) into a frozen
`Settings`. Real creds live in `.env` (gitignored); `.env.example` ships placeholders.

## Deployment (Docker)

The server speaks **stdio**, so a container is launched per session by the MCP client (`docker run -i`),
not run as a long-lived service — no ports are published, and Compose isn't needed.

```dockerfile
# Dockerfile
FROM python:3.11-slim
WORKDIR /app
COPY pyproject.toml README.md ./
COPY src ./src
RUN pip install --no-cache-dir .
ENTRYPOINT ["python", "-m", "smart_search.server"]   # stdio MCP server
```

`.dockerignore`: `.venv .git .env __pycache__ *.pyc plans`.

**DB connectivity from the container** (Postgres runs on the host):
- macOS/Windows → set `DB_HOST=host.docker.internal`.
- Linux → add `--network host` and keep `DB_HOST=localhost`.

```bash
docker build -t smart-search .
# manual smoke test:
docker run -i --rm --env-file .env -e DB_HOST=host.docker.internal smart-search
```

Register the dockerized server with a client:
```bash
claude mcp add smart-search -- \
  docker run -i --rm --env-file /…/smart-search/.env -e DB_HOST=host.docker.internal smart-search
```
(`-i` is required so the client can hold stdin open; `--rm` cleans up each session.)

## Verification plan

Run (after venv approval):
```bash
.venv/bin/smart-search                              # stdio
.venv/bin/mcp dev src/smart_search/server.py        # Inspector during dev
```
Register with Claude:
```bash
claude mcp add smart-search -- /…/.venv/bin/python -m smart_search.server
```
or Claude Desktop `claude_desktop_config.json` with a `command/args/env` block.

End-to-end test prompts (data window **2026-05-26 → 06-01**):
1. "List the cameras" → 2 rows (cam1 active 1069, cam2 inactive 772, Bangkok first/last seen).
2. Thai: "หาผู้ชายใส่เสื้อสีส้มที่กล้อง gunnolab-test วันที่ 26 พ.ค. ช่วงเช้า" → `search_detections(camera=1, gender=male, top_color=ORANGE, 06:00–11:00 local)` + coverage note.
3. Thai yellow: "มีใครใส่เสื้อสีเหลืองไหม" → RGB-fallback branch, ref (255,255,0), `top_r::int` guarded → nearest rows + "no YELLOW; approximate" note.
4. "ช่วงไหนคนเยอะที่สุดที่กล้อง 1 วันที่ 26 พ.ค." → `find_loitering(camera=1)` → busiest Bangkok 10-min windows ranked.
5. `get_detection(1)` → `find_similar_faces(1, 0.6)` → cosine-similar detections + heuristic note.
6. Guards: `run_sql("SELECT count(*) FROM face_attribute")`→1841 · `SELECT * FROM face_attribute`→capped (`capped:true`) · `DELETE FROM video`→rejected (and blocked server-side by read-only txn).

## Risks / caveats (surface these in answers)

1. **RGB color fallback is noisy** — stored RGB is dark/desaturated, channel order uncertain → always best-effort; consider data-derived per-label centroids if accuracy matters.
2. **`top_r` is TEXT** — cast `NULLIF(top_r,'-')::int` + numeric regex to avoid runtime errors.
3. **Low attribute coverage** (gender/age ~31%, top color 74%, bottom 57%) — report it so "no rows" ≠ "nobody matched".
4. **Watchlist matching impossible now** (empty embeddings) — out of scope; revisit if populated.
5. **No identity / direction / entry-exit** — "same person"=cosine heuristic, "walking in"=detected-at-camera; communicate these reductions.
6. **Scale** — full embedding scan is fine at 1,841 rows; at larger volumes pre-filter by time/camera (already params).
7. **Count on `face_attribute` (1,841), never `video` (57,692).**
