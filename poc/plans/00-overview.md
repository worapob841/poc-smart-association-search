# Smart Search Chat — POC overview

A small chat web app that demonstrates what the existing **face/CCTV database can answer today**, in
Thai or English, using a **local LLM**. It is built for a PM demo: you type a question, the assistant
reasons over the **live, read-only** data with a set of safe tools, and streams back an answer — showing
its thinking and the tools it used along the way.

> **New to AI agents?** Start with [`04-agent-loop-explained.md`](04-agent-loop-explained.md).
> **Want the technical map** (components, streaming contract, config)? See
> [`01-architecture.md`](01-architecture.md). **Video questions** are handled by a subagent — see
> [`03-video-understanding.md`](03-video-understanding.md).

## Why this exists

The PM wishlist (`Smart Search.docx.md`) is broad — vehicles, license plates, events, maps, cross-camera
tracking, watchlists. The database the system actually runs on today is **face-only**. This POC exists to
make the *real, current* capability **tangible and honest**: instead of slideware promises, you can ask
real questions and see exactly what comes back — including an honest "we don't have that data."

For the full feature-by-feature can/can't map against the PM document, see
[`../../plans/pm/03-feature-gap-analysis.md`](../../plans/pm/03-feature-gap-analysis.md).

## What it is (scope)

- **Typed chat, Thai or English.** The assistant replies in the user's language (default Thai).
- Answers come from the **live local database** through safe, read-only tools (camera list, attribute
  search, busy-time / "loitering" estimate, similar / recurring faces, detection detail, a guarded
  read-only SQL escape hatch, and schema description).
- **Face images are shown on demand** — only when the user actually asks to see faces (and only when an
  image source is configured). The chat is text-first by default.
- A **video subagent** (`analyze_video`) can watch a short clip to answer behavior/event questions
  (loitering, running, crowding, fall, fighting) on a **best-effort** basis. It is currently
  **experimental/unstable** on this build — see [`03-video-understanding.md`](03-video-understanding.md).
- Every turn **streams live**: the model's reasoning (when the build surfaces it), the tool calls it
  makes, and then the answer token-by-token.

## What runs under the hood (one paragraph)

A local **llama.cpp `llama-server`** (OpenAI-compatible) runs the **Gemma** model with **native
tool-calling** and **native reasoning**. A **FastAPI** backend (`poc/server.py`) streams everything to
the browser over SSE, and a **React + Vite** single-page app (`poc/web`) renders the thinking, tool steps,
and the final answer. The tools reuse the existing read-only data layer — nothing in `src/` is changed,
and the database is enforced read-only. Full detail lives in [`01-architecture.md`](01-architecture.md).

## What it can and can't do (be honest)

**Can do today**

- Search **people** by attributes: gender, approximate age, top/bottom clothing color, plus glasses /
  mask / bag flags.
- Find **similar faces** to a detection already in the database, and **recurring faces** (the same person
  appearing across multiple detections), with similarity scores, camera, and time.
- Report **busy periods** and a "loitering"-style estimate from when a camera saw many people.
- Look up a **single detection's** detail, list **cameras**, and run **guarded read-only SQL**.
- Show **face thumbnails** when asked (if an image source is configured).

**Can't do today** (no data, not a missing feature)

- **No vehicles or license plates (LPR).**
- **No events** (intrusion, line-crossing, fire/smoke, etc.) — the "loitering" answer is a crowd-density
  estimate, not a real event feed.
- **No identities / names / watchlist**, **no cross-camera tracking / direction**, **no map / GIS**.
- **No face match from an uploaded photo** (would need a dedicated face-embedding model and access to the
  image files).

## Data realities (the numbers behind the honesty)

- **~1,841 face detections** from **2 cameras** (`gunnolab-test` active, `gunnolab-ui-test` inactive),
  spanning **26 May → 2 Jun 2026** (Asia/Bangkok). All times are shown in Bangkok time.
- **Coverage is partial:** gender/age recorded on **~31%** of detections; top-color on **~74%**,
  bottom-color on **~57%**.
- **Stored colors:** BLACK, BLUE, GRAY, GREEN, ORANGE, PINK, RED, WHITE. **There is no YELLOW** (and no
  purple/brown) — such queries are answered with the **nearest available color and flagged** as such.
- **"No result" can mean "not recorded," not "nobody matched."** The assistant is prompted to say so
  rather than over-promise.

## Run (pointer)

Setup is in [`01-architecture.md`](01-architecture.md): relaunch `llama-server`, install the Python
deps, build the React app (`poc/web`), then start `poc/server.py`. Optional face thumbnails and video
clips require serving the remote storage volumes read-only — see
[`02-storage-volumes.md`](02-storage-volumes.md).

## Out of scope (this POC)

Image upload; vehicle / LPR / identity / map; and true face-match from an arbitrary uploaded photo.
Video **event** understanding is *in scope* via the video subagent, but best-effort and currently
experimental.
