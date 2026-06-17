# Smart Search Chat — POC

A **React + Vite** chat web app (on a **FastAPI** backend) that answers Thai/English questions over the
live face DB, driven by a **local LLM via llama.cpp `llama-server`**, with face thumbnails the model can
show inline, on demand. The model uses **native tool-calling** and (when surfaced) **native reasoning**.
A **video subagent** watches
the actual CCTV clips for behavior/event questions. Built to show the PM what's possible today.

Overview: [`plans/00-overview.md`](plans/00-overview.md) ·
**Architecture: [`plans/01-architecture.md`](plans/01-architecture.md)** ·
Storage/volumes: [`plans/02-storage-volumes.md`](plans/02-storage-volumes.md) ·
Video subagent: [`plans/03-video-understanding.md`](plans/03-video-understanding.md) ·
Agent loop (beginner): [`plans/04-agent-loop-explained.md`](plans/04-agent-loop-explained.md) ·
Feature gap map: [`../plans/pm/03-feature-gap-analysis.md`](../plans/pm/03-feature-gap-analysis.md)

> Migration note: this POC was originally built on **vLLM + Gradio** with a custom **JSON-action**
> protocol. It now runs on **llama.cpp + FastAPI + React/Vite** with **native tool-calling** — see
> [`plans/01-architecture.md`](plans/01-architecture.md). `poc/app.py` (Gradio) is **deprecated** —
> use `server.py` + the `web/` build below.

## What it can answer

Camera list, attribute search (gender/age/clothing color/glasses/mask/backpack), busy-times/loitering
proxy, similar-faces, recurring-person, detection detail, guarded free-form SQL — all read-only — plus
**video event detection** (loitering/running/crowd/fall/fighting) via the video subagent.
It is honest about gaps (no vehicles/LPR/identity/map in the structured data; ~31% gender-age
coverage; no yellow; video events are best-effort visual inference).

## Setup

Python deps live in the repo `.venv`: the `smart_search` package plus `openai`, `fastapi`,
`uvicorn[standard]`. If recreating:

```bash
python3 -m venv .venv
.venv/bin/pip install -e . openai fastapi "uvicorn[standard]"
```

DB access reuses the project's root `.env` (`DB_HOST=localhost`, `face_platform_test_db`); run from
the **repo root** so it's picked up. The POC's own knobs (llama.cpp endpoint, image/clip URLs, bind
host) live in **`poc/.env`** — copy the template and edit:

```bash
cp poc/.env.example poc/.env   # then set LLM_BASE_URL to your llama-server (default 127.0.0.1:8080/v1)
```

`server.py` loads `poc/.env` automatically. Both files are gitignored (no secrets are committed).

### 1. llama.cpp (the LLM)

The chat and the video subagent both talk to one OpenAI-compatible **llama.cpp `llama-server`**
endpoint. **Relaunch it with `--jinja --reasoning-format auto`** — `--jinja` activates the GGUF chat
template (the linchpin that turns on native tools + the reasoning channel); `--reasoning-format auto`
splits the model's thinking into a separate `reasoning_content` field:

```bash
llama-server -hf google/gemma-4-26B-A4B-it-qat-q4_0-gguf:Q4_0 -c 131072 -fa on \
  --cache-type-k q4_0 --cache-type-v q4_0 -b 512 -ub 512 --jinja --reasoning-format auto
```

Verify with `GET http://127.0.0.1:8080/props` that `chat_format` is tool-aware (NOT `"Content-only"`)
after the relaunch.

Point the app at it:
- `LLM_BASE_URL` — e.g. `http://127.0.0.1:8080/v1` (**required**).
- `LLM_MODEL` — **optional**; auto-detected from `/v1/models` if unset
  (`google/gemma-4-26B-A4B-it-qat-q4_0-gguf:Q4_0`).
- `LLM_API_KEY` — `EMPTY`; llama-server needs no key (the SDK just wants a non-empty string).

> **Native tool-calling.** The agent sends the 9 tools as OpenAI function schemas; gemma-4 emits real
> `tool_calls`, the loop runs each tool, feeds the result back, and the **final answer streams
> token-by-token**. The chat shows each step live — a 🔧 tool-step card per call (name + args, result
> preview), then the streamed answer. **Faces are shown on demand:** the model decides when to display them
> and emits a safe inline-HTML face grid (sanitized by the frontend) referencing the image URLs the tools
> return — so a count question gets a clean text answer, while "show me their faces" gets a thumbnail grid.

> **Native reasoning (💭 Thinking) — with an honest fallback.** Requests pass
> `extra_body={"chat_template_kwargs": {"enable_thinking": true}}` to open gemma's thought channel; with
> `--reasoning-format auto`, llama-server returns those tokens as `reasoning_content`, which the UI shows
> in a collapsible **Thinking** panel (open while streaming, auto-collapses on the final answer). If your
> build does **not** surface `reasoning_content` (no delta arrives), **no Thinking panel is shown** — the
> app never fabricates reasoning. Tools and answers still work either way.

### 2. Face thumbnails (optional but nice for the demo)

The crop images live in Docker volumes on another machine. Only `faces`, `bodies`, `videos` are
referenced by this DB — see [`plans/02-storage-volumes.md`](plans/02-storage-volumes.md) for the full
mapping. First confirm the on-disk layout (read-only) by running
[`../scripts/remote_volume_inventory.sh`](../scripts/remote_volume_inventory.sh) on that machine.

Then serve them **read-only** (`:ro` mounts, GET-only server) and forward the port:

```bash
# on the host with the volumes:
docker run --rm -p 8081:8081 \
  -v face-platform_face-platform-faces:/srv/faces:ro \
  -v face-platform_face-platform-bodies:/srv/bodies:ro \
  -v face-platform_face-platform-videos:/srv/videos:ro \
  -w /srv python:3-slim python -m http.server 8081

# on this machine:
ssh -L 8081:localhost:8081 <user>@<thatbox>
export IMAGE_BASE_URL="http://localhost:8081/"
```

If `IMAGE_BASE_URL` is unset, the app still works — it just skips thumbnails.

### 3. Video event detection (optional)

The `analyze_video` subagent watches a clip with the **same llama.cpp server** (gemma-4 does video).
By default it **downloads the clip and inlines it as a base64 data URI** in the content part the gemma
template expects — so the server does **not** fetch a remote URL, and `VIDEO_PUBLIC_BASE_URL` is **not**
needed:

- `VIDEO_LLM_BASE_URL` — default = `LLM_BASE_URL` (set only if the video model is on a different host).
- `VIDEO_LLM_MODEL` — default = `LLM_MODEL` (gemma-4 on llama.cpp is video-capable).
- `VIDEO_PUBLIC_BASE_URL` — **only** needed if you switch to the URL-fetch path; then it's the clip base
  URL as reachable by the llama.cpp host (default = `IMAGE_BASE_URL`).

A 26B local model analyzing video is slow + best-effort; results always carry `confidence` + `reason`.

### 4. Build the frontend & run

The React UI lives in `poc/web` (Vite). Build it once, then serve everything from FastAPI:

```bash
cd poc/web && npm install && npm run build   # outputs poc/web/dist
cd ..       && .venv/bin/python server.py     # serves the SPA + /api on POC_HOST:POC_PORT
# open http://127.0.0.1:7860
```

`server.py` serves the built SPA from `poc/web/dist` and exposes `POST /api/chat` (SSE stream) and
`GET /api/health`. If `dist/` is missing, `GET /` returns a short "build the frontend" note instead of
crashing.

**Dev option (hot reload):** run the API and Vite separately —

```bash
.venv/bin/uvicorn server:app --reload --port 7860   # from poc/ (or: python server.py)
cd poc/web && npm run dev                            # Vite on :5173, proxies /api → :7860
# open http://127.0.0.1:5173
```

## Try (Thai)

- "มีกล้องอะไรบ้าง และแต่ละตัวมีคนเยอะแค่ไหน"
- "ผู้ชายใส่เสื้อสีส้ม ช่วงวันที่ 28 พ.ค. มีใครบ้าง"
- "หาคนใส่เสื้อสีเหลือง"  → ตอบเป็นสีใกล้เคียง พร้อมแจ้งว่าเป็นการประมาณ
- "ช่วงไหนคนเยอะที่สุดที่กล้อง gunnolab-test"
- "ขอรายละเอียดของ detection #<id>" / "หาคนหน้าเหมือน detection #<id>"
- "ดูคลิปของ detection #<id> มีพฤติกรรมผิดปกติไหม"  → video subagent (events + confidence)

## Notes / limits (v1)

- No image upload; no vehicle/LPR/identity/map features; "same person" is approximate
  (face-similarity, no identities). **Video events are best-effort visual inference** (confidence +
  reason), not a purpose-built analytics engine.
- Read-only is inherited from `src/smart_search` (read-only transaction + SQL guard + row caps);
  this POC adds no write paths; clips are read read-only.
- Env knobs: `LLM_BASE_URL`, `LLM_MODEL`, `LLM_API_KEY`, `VIDEO_LLM_BASE_URL`, `VIDEO_LLM_MODEL`,
  `VIDEO_PUBLIC_BASE_URL`, `IMAGE_BASE_URL`, `POC_HOST`, `POC_PORT`.
