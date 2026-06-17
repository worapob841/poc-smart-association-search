# 01 — Architecture (as built)

This is the authoritative architecture reference for the Smart Search POC **as it actually
runs today**. Every other doc defers to this one for component boundaries, contracts, and
configuration. If something here disagrees with code, the code wins — file an update.

For the product framing and what the POC is *for*, see [00-overview.md](00-overview.md).
For deep dives on specific concerns: storage/volumes in
[02-storage-volumes.md](02-storage-volumes.md), the video subagent in
[03-video-understanding.md](03-video-understanding.md), and a narrative walkthrough of the
agent loop in [04-agent-loop-explained.md](04-agent-loop-explained.md). Feature gaps relative
to the broader product vision live in
[../../plans/pm/03-feature-gap-analysis.md](../../plans/pm/03-feature-gap-analysis.md).

---

## 1. What this system is

A read-only chat assistant over a **face/CCTV analytics** database. A user asks a question in
natural language (Thai by default); a local LLM decides which read-only tools to call, the
tools query Postgres (and, for behavior questions, watch the actual video clip), and the model
writes the answer back. Nothing in the POC writes to the database.

The whole stack is local:

- **LLM**: a llama.cpp `llama-server` exposing an OpenAI-compatible API at
  `http://127.0.0.1:8080/v1`, running `google/gemma-4-26B-A4B-it-qat-q4_0-gguf:Q4_0`
  (131k context). It provides **native OpenAI tool-calling** and a **native reasoning
  ("thought") channel**.
- **Backend**: a FastAPI app (`poc/server.py`) that streams Server-Sent Events (SSE).
- **Frontend**: a React + Vite single-page app in `poc/web`.

> **No vLLM, no Gradio, no custom JSON-action protocol.** The POC uses the model's *native*
> tool-calling and *native* reasoning over the OpenAI-compatible API. (`poc/app.py`, the old
> Gradio entry point, is deprecated and unused.)

---

## 2. Component map

```
 Browser (React + Vite SPA, poc/web)
   │   POST /api/chat {message, history}
   │   ← text/event-stream (SSE): thinking / tool / observation / answer / final / error
   ▼
 FastAPI  poc/server.py
   │   - warms the DB pool at import (main thread)
   │   - runs the sync generator agent.run_turn() via iterate_in_threadpool
   │   - wraps each yielded event as one SSE "data:" record
   ▼
 Agent loop  poc/agent.py   (native tool-calling, MAX_STEPS=6)
   │                              ▲
   │  llm.chat_stream(msgs, tools=OPENAI_TOOLS)  │  ("reasoning"|"content"|"tool_calls")
   ▼                              │
 LLM client  poc/llm.py  ──────────────────►  llama.cpp llama-server  (OpenAI /v1, gemma-4)
   │                                              ▲
   │  for each requested tool call:               │  analyze_video sends the clip here too
   ▼                                              │  (non-streaming, input_video content part)
 Tools  poc/tools.py  (9 tools, dispatch + arg coercion + image enrichment)
   │            │                                 │
   │            └── video.py (analyze_video) ─────┘
   │            └── images.py (path → URL)
   ▼
 smart_search/*  (catalog, queries, embeddings, db)  ── READ-ONLY ──►  Postgres
                                                                       face_platform_test_db
```

Data flow in one sentence: **Browser → SSE → `server.py` → `agent.py` native loop →
`llm.py` → llama.cpp**, with `agent.py` dispatching tools in `tools.py`, which call the
read-only `smart_search` data layer against Postgres (and `video.py` for clips, `images.py`
for thumbnail URLs).

---

## 3. End-to-end request lifecycle

1. The SPA posts `{message, history}` to `/api/chat`. `history` is the prior
   `[{role, content}]` user/assistant text pairs (tool steps are **not** persisted by the UI).
2. `server.py` opens a `StreamingResponse` (`text/event-stream`) and iterates the synchronous
   generator `agent.run_turn(message, history)` inside a threadpool (`iterate_in_threadpool`)
   so the LLM round-trips and DB calls never block the event loop. Each yielded event becomes
   one SSE record: `data: <json>\n\n`.
3. `agent.run_turn` builds the message list (`system` prompt + history + user turn) and enters
   the native tool-calling loop (up to `MAX_STEPS = 6` passes):
   - It calls `llm.chat_stream(msgs, tools=tools.OPENAI_TOOLS)` and consumes the
     `("kind", payload)` tuples:
     - `"reasoning"` → emit `{"type":"thinking","delta":…}`
     - `"content"` → emit `{"type":"answer","delta":…}`
     - `"tool_calls"` → accumulate the requested calls (arrives once at stream end).
   - If **no** tool calls were requested, the streamed content *was* the final answer → emit
     `{"type":"final"}` and return.
   - Otherwise, append the assistant tool-call turn (`content: None`), then for each call:
     emit `{"type":"tool",name,args}`, run `tools.dispatch(name, args)`, emit
     `{"type":"observation","preview":…}`, and append a `role:"tool"` message with the
     JSON-serialized result capped to `OBSERVATION_CHARS = 6000`. Loop again so the model can
     read the observations and decide the next step.
4. The frontend appends deltas in arrival order, interleaving thinking and tool logs, and
   renders the final answer as sanitized Markdown/HTML.

---

## 4. Per-module reference

### `poc/server.py` — FastAPI backend + SSE + SPA host

- `POST /api/chat` with body `{message: str, history: [{role, content}]}` →
  `StreamingResponse(media_type="text/event-stream")`. Headers disable caching/buffering
  (`Cache-Control: no-cache`, `X-Accel-Buffering: no`). `_sse(event)` formats each event as
  `"data: " + json + "\n\n"`. A backstop `try/except` around the generator emits a final
  `{"type":"error",…}` if anything escapes `run_turn` (which already emits its own errors for
  LLM faults).
- `GET /api/health` → `{"status":"ok"}`.
- **DB pool warm-up at import** (see §8): `db.get_pool().wait(timeout=10.0)` runs in the main
  thread before uvicorn's loop starts. On failure it prints a warning and starts anyway (tool
  calls then surface honest DB errors).
- Loads `poc/.env` via `load_dotenv` (the llama.cpp/image knobs; DB creds come from the
  repo-root `.env` via `smart_search.config`).
- Serves the built SPA from `poc/web/dist` via `StaticFiles(html=True)` mounted at `/` **after**
  the API routes. If `dist/` is missing, it serves a short "build me" note instead of crashing.
- Binds `POC_HOST` (default `127.0.0.1`) and `POC_PORT` (default `7860`).

### `poc/agent.py` — native tool-calling loop

- Constants: `MAX_STEPS = 6`, `OBSERVATION_CHARS = 6000`.
- `SYSTEM_PROMPT` sections: **persona** (assistant for a READ-ONLY face/CCTV DB);
  **LANGUAGE** (reply in the user's language, default Thai); a note that tools are called via
  **native function-calling**; **WHEN TO USE `analyze_video`** (behavior/event questions —
  loitering, running, crowding, fall, fighting — find a detection first, then analyze the
  clip); **DATA REALITIES** (see §9 below / [00-overview.md](00-overview.md)); and
  **PRESENTATION** rules (concise text, always include detection IDs; a SAFE inline-HTML subset
  is allowed; show face *images only when the user asks*, built into a `class="faces"` grid
  from `face_url`/`sample_face_urls`, never inventing URLs).
- `run_turn(message, history)` is a **generator of delta-semantic events** the frontend
  *appends* (see §6). The loop logic is described in §5.
- Helpers: `_history_msgs` maps prior `{role, content}` text pairs (skips empties/tool steps);
  `_error_message` turns connection/timeout errors into a friendly Thai "llama-server not
  reachable" message; `_preview` builds the short observation snippet (counts of
  `results`/`clusters`/`cameras`/`events`/`rows`/`buckets`, or a `count`, or a truncated JSON
  dump).

### `poc/llm.py` — OpenAI-compatible client layer

Shared by both the chat agent and the video subagent so they can target different
models/endpoints from env without duplicating client setup.

- `DEFAULT_BASE_URL = "http://127.0.0.1:8080/v1"`, `DEFAULT_MODEL` = the gemma id.
- `base_url()` reads `LLM_BASE_URL` (default `DEFAULT_BASE_URL`).
- `get_client(url)` caches an `OpenAI` client per URL; `api_key` comes from `LLM_API_KEY`
  (default `"EMPTY"` — llama.cpp ignores it, but the SDK requires a non-empty string).
- `get_model(model, env="LLM_MODEL")` precedence: explicit arg → env var →
  `/v1/models` autodetect (first loaded model) → `DEFAULT_MODEL`.
- `_enable_thinking_extra_body()` → `{"chat_template_kwargs": {"enable_thinking": True}}`,
  passed as `extra_body` to turn on gemma's reasoning channel per request.
- `_resolve_max_tokens(value, env, default)` — see §7.
- `chat(...)` — **non-streaming** completion returning the visible text as a `str`. Passes
  multimodal content-part lists through unchanged (used by `analyze_video`).
- `chat_stream(messages, *, tools=None, tool_choice="auto", …)` — streaming generator yielding
  `("kind", payload)` tuples (see §7 for the full contract).
- `extract_json(text)` — tolerant single-object JSON parser (code-fence/brace-scan fallback);
  still used by `video.py` to parse the video model's JSON report.

### `poc/tools.py` — tool registry + dispatch

- **9 tools**: `describe_schema`, `list_cameras`, `search_detections`, `find_loitering`,
  `get_detection`, `find_similar_faces`, `find_recurring_faces`, `run_sql`, `analyze_video`.
- `TOOLS` maps each name to `{fn, desc, args}`; `OPENAI_TOOLS` is the matching list of OpenAI
  function schemas passed to `chat_stream`. Enums steer the model: `gender` ∈ `male|female`;
  garment colors ∈ the 8 stored values `BLACK, BLUE, GRAY, GREEN, ORANGE, PINK, RED, WHITE`.
  Time args are `'YYYY-MM-DD HH:MM'` (Asia/Bangkok).
- `dispatch(name, args)`: looks up the tool, coerces JSON args to the declared types
  (`_coerce_args`/`_coerce`, dropping `None`/empty values), runs the function, calls
  `_enrich_images`, and returns the result. Errors are caught and returned as
  `{"error": "tool_failed", "tool": …, "message": …}` so the loop stays alive (unknown tools →
  `{"error":"unknown_tool",…}`).
- `_enrich_images(name, result)` attaches image URLs so the model can reference specific faces:
  `face_url` on `find_similar_faces` rows, and `sample_face_urls` (≤3) on `find_recurring_faces`
  clusters, resolved via `images.to_url`. URL fields are **omitted** when `IMAGE_BASE_URL` is
  unset (`to_url` returns `None`).
- `images_from_result()` and `_caption()` are now **unused** — faces are rendered from
  model-emitted HTML, not an automatic gallery.
- `run_sql` is a **guarded** SELECT/WITH-only escape hatch (row-capped, Bangkok tz), enforced
  in the `smart_search` data layer.

### `poc/video.py` — `analyze_video` subagent

Resolves a clip (by `detection_id`, or `camera` + time window), downloads the bytes itself
(llama.cpp does **not** fetch remote media), inlines them as a base64 **`input_video`** content
part, sends them via `llm.chat()` (non-streaming), and parses a JSON event report. Full detail
is in [03-video-understanding.md](03-video-understanding.md); the essentials:

- `_fetch_clip_b64(url)` returns **raw** base64 (no `data:` URI prefix — the server decodes the
  `data` value directly). Guarded by `VIDEO_MAX_BYTES` (default 64 MB).
- `_video_content_part(b64, fmt)` →
  `{"type": "input_video", "input_video": {"data": b64, "format": fmt}}` (`fmt` ∈ `mp4|ogg|auto`
  via `_fmt_for`).
- Returns a structured report: `{people_count, description, events:[{type, present, confidence,
  reason}], …}`. `EVENT_TYPES = loitering, running, crowd_gathering, fall, fighting`.
- Env: `VIDEO_LLM_BASE_URL`/`VIDEO_LLM_MODEL` (inherit the main endpoint/model if unset),
  `VIDEO_LLM_MAX_TOKENS` (default 900), `VIDEO_PUBLIC_BASE_URL` (download base; falls back
  `VIDEO_PUBLIC_BASE_URL` → `VIDEO_BASE_URL` → `IMAGE_BASE_URL`), `VIDEO_MAX_BYTES`, `VIDEO_CONTENT_PART` (`"video"` default = `input_video`;
  `"frames"` is a STUB that raises `NotImplementedError`).
- Error codes: `video_access_not_configured`, `video_download_failed`, `video_model_failed`,
  `video_frames_not_implemented`.

> **Stability note:** native video is currently **unstable** on the verified build (the clip
> decode crashed the server). See §10 and [03-video-understanding.md](03-video-understanding.md).

### `poc/images.py` — image path → URL

- `to_url(path)` = `IMAGE_BASE_URL` + path, or `None` if the base is unset.
- `enabled()` / `base_url()` helpers. Face/body crops live in a Docker volume on another machine;
  serve that volume root statically and SSH-forward it, then point `IMAGE_BASE_URL` at it. With
  it unset, thumbnails are simply disabled and the app still works. See
  [02-storage-volumes.md](02-storage-volumes.md).

---

## 5. The native tool-calling loop

`run_turn` runs up to `MAX_STEPS = 6` passes. Per pass:

1. Stream the model with the tool schemas attached:
   `for kind, payload in llm.chat_stream(msgs, tools=tools.OPENAI_TOOLS):`
   - `"reasoning"` → yield `{"type":"thinking","delta":payload}`
   - `"content"` → yield `{"type":"answer","delta":payload}`
   - `"tool_calls"` → capture the list (arrives once at stream end)
   - A failure here (most often: llama-server unreachable) yields
     `{"type":"error","message":…}` and ends the turn.
2. **No tool calls?** The streamed content *was* the final answer → yield `{"type":"final"}`
   and return.
3. **Tool calls present?** Append the assistant tool-call message with `content: None` (any
   prose streamed in this pass was already shown live and is *not* replayed into history, to
   avoid duplicating it with the next pass's final answer; gemma normally routes such prose to
   the reasoning channel anyway). Then for each requested call:
   - yield `{"type":"tool","name":…,"args":…}` (args parsed from the JSON arguments string;
     non-dict/garbage → `{}`),
   - run `tools.dispatch(name, args)`,
   - yield `{"type":"observation","preview": _preview(result)}`,
   - append a `role:"tool"` message whose `content` is the JSON-serialized result truncated to
     `OBSERVATION_CHARS = 6000`.
   Then loop so the model can read the observations and decide the next step.
4. If the loop exhausts all 6 steps without a final answer, yield a Thai "couldn't conclude in
   the allotted steps" message as an `answer` delta, then `{"type":"final"}`.

The **6000-char observation cap** bounds how much tool output is fed back per step, keeping the
context from ballooning across multiple tool rounds.

---

## 6. SSE event contract

`run_turn` yields plain dicts; `server.py` serializes each as one SSE `data:` record. **All
text events carry deltas — the frontend appends them.**

| `type`        | Fields            | Meaning / frontend behavior |
|---------------|-------------------|------------------------------|
| `thinking`    | `delta: str`      | A fragment of the model's reasoning channel. Appended to the current thinking segment. May never appear (reasoning is optional). |
| `tool`        | `name: str`, `args: object` | A tool call is about to run. Starts a new tool block (which ends the current thinking segment, producing the interleave). |
| `observation` | `preview: str`    | Short result snippet for the tool that just ran. Attached to the most recent tool block lacking one. **No gallery.** |
| `answer`      | `delta: str`      | A fragment of the visible answer. Appended to the current answer segment. |
| `final`       | *(none)*          | Turn complete; the assistant message stops streaming. **No gallery.** |
| `error`       | `message: str`    | A fatal error for the turn (e.g. llama-server unreachable); marks the message errored and stops streaming. |

Notes: `observation` and `final` carry **no** image gallery — faces are model-emitted HTML, not
an auto-dump. Because `thinking`/`answer` use delta semantics, the UI concatenates fragments in
arrival order; consecutive same-type deltas extend one block, and a different type starts a new
block (this is what interleaves thinking ↔ tool ↔ answer chronologically).

---

## 7. `llm.chat_stream` tuple contract, `enable_thinking`, and `_resolve_max_tokens`

### `chat_stream(messages, *, tools=None, tool_choice="auto", model=None, base_url=None, temperature=0.3, max_tokens=None)`

Yields `("kind", payload)` tuples as the model generates:

- `("reasoning", <delta>)` — a chain-of-thought fragment from `delta.reasoning_content`. **May
  never appear** (only present when the reasoning channel is on and the model uses it).
- `("content", <delta>)` — a visible-answer fragment from `delta.content`.
- `("tool_calls", [{id, name, arguments}, …])` — emitted **once** at stream end. Tool-call
  fragments are accumulated by `index`: `id` + `name` arrive once, `arguments` stream as a
  string and are concatenated. Emitted when the model finishes on tools
  (`finish_reason == "tool_calls"`) or whenever any named call accumulated (some builds don't
  set `finish_reason` reliably while streaming tool calls).

Pass `tools` (the OpenAI schemas) + `tool_choice` to enable native function-calling.

### `enable_thinking`

Every `chat_stream` call sends
`extra_body={"chat_template_kwargs": {"enable_thinking": True}}`, which turns on gemma's native
reasoning channel for that request. The streamed `reasoning_content` deltas become the
`thinking` SSE events.

### `_resolve_max_tokens(value=None, env="LLM_MAX_TOKENS", default=1024)`

Resolves the per-call output cap (OpenAI `max_tokens` → llama.cpp `n_predict`):

- **Precedence:** explicit `value` → env var → `default`.
- Returns `None` for "unlimited" — any of `0`, `-1`, blank, `none`, `unlimited`, `inf`. When
  `None`, callers **omit** `max_tokens` entirely, so llama.cpp uses its `n_predict = -1` default
  (generate until EOS / the context window).
- Otherwise returns `int(value)`.

`LLM_MAX_TOKENS` defaults to `1024`. The video subagent resolves its own cap from
`VIDEO_LLM_MAX_TOKENS` (default `900`).

---

## 8. DB pool warm-up at import

`server.py` calls `db.get_pool().wait(timeout=10.0)` **at import time, in the main thread**,
before uvicorn's event loop starts.

Why: `run_turn` runs inside an anyio worker thread (`iterate_in_threadpool`). If the pool were
created lazily, the *first* request would create it inside that worker thread and
`psycopg_pool` would raise a `PoolTimeout` acquiring connections. Warming it eagerly in the main
thread avoids that. If the DB is down at startup, the warm-up logs a warning and the server
starts anyway; tool calls then return honest DB errors until the database is reachable.
`atexit` closes the pool on shutdown.

---

## 9. Read-only guarantees and data realities

**Read-only is enforced at multiple layers:**

- The POC never issues writes — tools are thin adapters over the `smart_search` *query* layer.
- `run_sql` is guarded to **SELECT/WITH only** and row-capped.
- The database connection runs with `default_transaction_read_only = on`.
- `src/` (the `smart_search` package) is never modified by the POC.

**Data realities the assistant must respect** (full detail in
[00-overview.md](00-overview.md)):

- Face detections only: **~1,841 detections**, **2 cameras** (`gunnolab-test` active,
  `gunnolab-ui-test` inactive), **26 May – 2 Jun 2026** (Asia/Bangkok).
- `gender`/`age` on only **~31%** of detections; top-garment color **~74%**, bottom **~57%**.
- Stored colors: **BLACK, BLUE, GRAY, GREEN, ORANGE, PINK, RED, WHITE** — **no YELLOW**;
  yellow/purple/brown are answered as the nearest stored color and flagged approximate.
- **No** vehicles/LPR, identities/names, watchlist, direction/entry-exit, or map/GIS.
- "No result" can mean "**not recorded**", not "nobody matched" — the model is told to say so.
- Times are Asia/Bangkok; time args are `'YYYY-MM-DD HH:MM'`.

---

## 10. The frontend (React + Vite, `poc/web`)

JavaScript SPA. The core idea: an assistant message is an **ordered `blocks` timeline** built
in *arrival order*, so thinking and tool logs interleave chronologically.

- **`App.jsx`** — holds the message list. `handleEvent(evt)` applies each SSE event to the
  in-flight (last) assistant message with **immutable** updates:
  - `thinking`/`answer` deltas extend the current same-type block, or push a new one;
  - `tool` pushes a new tool block (which ends any open thinking segment → interleave);
  - `observation` attaches to the most recent tool block without one;
  - `final`/`error` stop streaming.
  The result is a chronological sequence like
  `thinking → tool + observation → thinking → tool → … → answer`.
  `buildHistory()` reconstructs prior turns for the backend as the **concatenation of `answer`
  blocks** per completed assistant message (tool/thinking steps are ephemeral).
  Streaming uses an `AbortController` so the user can stop a turn.
- **`Message.jsx`** — renders the blocks in order:
  - `ThinkingPanel` — collapsible reasoning panel, open while the last block is still streaming;
  - `ToolStep` — collapsible card showing the tool name, args, and observation preview;
  - answer blocks via `ReactMarkdown` + `remarkGfm` + `rehypeRaw` + `rehypeSanitize(schema)`.
- **On-demand sanitized-HTML faces (no auto-gallery).** There is no automatic image dump. The
  model decides when to show faces (only when the user asks) by emitting a safe inline-HTML
  `class="faces"` grid built from the `face_url` / `sample_face_urls` in the tool results.
  Safety is enforced by the sanitize **allowlist** (extends `defaultSchema`):
  - adds tags `figure`, `figcaption`, `img`, `div`, `span` (on top of the defaults, which
    already allow `table`, `a`, lists, headings, `strong`/`em`);
  - allows `img` attrs `[src, alt, title, loading, width, height, className]` and `className` on
    any element;
  - restricts `src` protocols to `http`/`https`;
  - `defaultSchema` continues to strip `script`, inline `style`, `on*` handlers, and `iframe`.
  `rehypeRaw` parses the model's raw HTML; `rehypeSanitize` then prunes it to the allowlist.
  Links open in a new tab; images render as lazy inline thumbnails.
- **`api.js`** — `streamChat(...)` POSTs to `/api/chat` and consumes SSE via
  `@microsoft/fetch-event-source`, parsing each `data:` line to a JSON event and calling
  `onEvent`. Throwing in `onerror` stops the library's auto-retry.
- **Build/dev**: `vite.config.js` proxies `/api` → `http://127.0.0.1:7860` in dev and emits the
  production build to `dist/` (served by FastAPI). Dependencies: react 18.3.1, react-dom
  18.3.1, react-markdown 9, rehype-raw 7, rehype-sanitize 6, remark-gfm 4,
  @microsoft/fetch-event-source 2; dev: vite 5.4, @vitejs/plugin-react 4.3.

---

## 11. Configuration matrix

All knobs are environment variables (the LLM/image knobs are read from `poc/.env`). No secrets
appear here — the DB password lives in the repo-root `.env`, loaded by `smart_search.config`.

| Env var                 | Default                  | Purpose |
|-------------------------|--------------------------|---------|
| `LLM_BASE_URL`          | `http://127.0.0.1:8080/v1` | Main llama.cpp OpenAI endpoint. |
| `LLM_MODEL`             | autodetect (`/v1/models`) | Chat model id; falls back to the gemma default. |
| `LLM_API_KEY`           | `EMPTY`                  | Ignored by llama.cpp; the SDK needs a non-empty string. |
| `LLM_MAX_TOKENS`        | `1024`                  | Per-call output cap; `0`/`-1`/blank/`unlimited` = no cap (omit → `n_predict -1`). |
| `VIDEO_LLM_BASE_URL`    | inherit main            | Video subagent endpoint (defaults to `LLM_BASE_URL`). |
| `VIDEO_LLM_MODEL`       | inherit main            | Video subagent model (defaults to the main model). |
| `VIDEO_LLM_MAX_TOKENS`  | `900`                   | Output cap for the video report. |
| `VIDEO_PUBLIC_BASE_URL` | `VIDEO_BASE_URL`→`IMAGE_BASE_URL`        | Clip download base reachable by *this backend* (it downloads + inlines bytes). |
| `VIDEO_CONTENT_PART`    | `video`                 | `video` = `input_video` part; `frames` is a not-implemented stub. |
| `VIDEO_MAX_BYTES`       | `64 MB`                 | Max clip size to inline (guard against context/RAM blow-up). |
| `IMAGE_BASE_URL`        | *(unset)*               | Thumbnail base; unset = thumbnails off (app still works). |
| `POC_HOST`              | `127.0.0.1`             | Backend bind host. |
| `POC_PORT`              | `7860`                  | Backend bind port. |

---

## 12. How to run

1. **Start llama.cpp.** Relaunch `llama-server` with `--jinja --reasoning-format auto`
   (recommended). On the verified build, native tools + reasoning also worked in the default
   mode because the GGUF chat template applies whenever `tools`/`enable_thinking` are present.
2. **Backend deps:** `pip install fastapi uvicorn[standard]` (plus the existing `smart_search`
   dependencies).
3. **Build the SPA:** `cd poc/web && npm install && npm run build` (emits `dist/`).
4. **Run the server:** `python poc/server.py` (binds `POC_HOST`/`POC_PORT`).
5. **Dev mode (optional):** run `npm run dev` (Vite on `:5173`, proxies `/api`) alongside the
   FastAPI server (e.g. `uvicorn poc.server:app`).

Read-only is enforced throughout (guarded `run_sql` + `default_transaction_read_only = on`);
`src/` is never modified.

---

## 13. Known limits

- **Native video is unstable on the verified build.** The `input_video` content part is the
  correct shape (the earlier `video_url` → 400 "unsupported content[].type" is fixed), but the
  server **crashed** decoding a ~3 MB clip (`APIConnectionError`; the port went down). The
  robust fallback would be frame-sampling (ffmpeg → `image_url` frames), which is **not yet
  implemented** (`VIDEO_CONTENT_PART=frames` raises `NotImplementedError`). Image thumbnails are
  unaffected. See [03-video-understanding.md](03-video-understanding.md) for detail.
- **Bounded loop.** A turn runs at most `MAX_STEPS = 6` tool passes; complex questions needing
  more steps end with a "couldn't conclude" message.
- **Observation truncation.** Tool results fed back to the model are capped at
  `OBSERVATION_CHARS = 6000`, so very large results are summarized rather than fully replayed.
- **Reasoning is optional.** The `thinking` stream may never appear depending on the model/build.
- **Thumbnails/clips require port-forwarded volumes.** With `IMAGE_BASE_URL` /
  `VIDEO_PUBLIC_BASE_URL` unset, faces and video analysis are disabled but the rest of the app
  works. See [02-storage-volumes.md](02-storage-volumes.md).
- **Honest "no data".** Because much of the data is sparse (see §9), a "no result" answer may
  mean "not recorded" rather than "nobody matched"; the assistant is instructed to say so.
