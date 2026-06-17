# Video understanding subagent (`analyze_video`)

A second capability the chat agent can call to **watch the actual CCTV clip** and report behavior the
structured face DB cannot express. The agent reaches for it on behavior/event questions — loitering,
running, crowding, a fall, fighting — typically *after* a `search_detections` / `find_loitering` call
has produced a concrete `detection_id` to anchor on.

This is `analyze_video`, one of the 9 tools in `poc/tools.py`, implemented in `poc/video.py`. It runs
against the same local llama.cpp `llama-server` (OpenAI-compatible, `http://127.0.0.1:8080/v1`) that
serves the main chat — see [01-architecture.md](01-architecture.md) for the overall stack.

> **Verified status (2026-06-16, build b9630): native video is currently UNSTABLE.** The request shape
> is correct (`input_video` content part — the earlier `video_url` → `400 "unsupported content[].type"`
> is fixed), but the server **crashed decoding a ~3 MB clip** (`APIConnectionError`, the port went
> down). The robust fallback is frame-sampling (`VIDEO_CONTENT_PART=frames`, ffmpeg → `image_url`
> frames), which is **NOT implemented yet** (it is a stub that raises). Treat this subagent as
> best-effort / experimental. Face image thumbnails and display are unaffected.

## Flow (`poc/video.py` → `analyze_video`)

1. **Resolve the clip.** Either a `detection_id` → `queries.get_detection().video_path` (reused from
   `src/`), or `camera` + `start_local` / `end_local` → the first matching `video` row (Bangkok tz).
   Returns `{video_path, camera, detected_at, video_id}` or an error (`detection_not_found`,
   `camera_not_resolved`, `no_clip_found`).
2. **Build the download URL** = `VIDEO_PUBLIC_BASE_URL` (falling back to `VIDEO_BASE_URL` /
   `IMAGE_BASE_URL`) + `video_path`. Paths come from the DB and are refused if they contain a scheme
   (`://`) or parent traversal (`..`). If no base is configured → `video_access_not_configured`.
3. **Download + inline as RAW base64.** llama.cpp does **not** fetch remote media URLs, so the POC
   downloads the bytes itself (`_fetch_clip_b64`) and base64-encodes them. The result is **bare
   base64 — NOT a `data:` URI** (the server base64-decodes the `data` field directly; a `data:` prefix
   would corrupt the decode). A `VIDEO_MAX_BYTES` guard (default 64 MB) prevents inlining an enormous
   clip into one request.
4. **One non-streaming `llm.chat()` call** with a multimodal message: a text instruction plus the
   `input_video` content part `{"type":"input_video","input_video":{"data":<b64>,"format":<fmt>}}`.
   `format` is `mp4` / `ogg` / `auto` (derived from the file extension; the server reads only `data`,
   so format is advisory). The instruction asks for **JSON only**.
5. **Parse the JSON report** (`llm.extract_json`) and return the structured result below.

## Request shape

The user message carries two content parts:

```jsonc
{ "type": "text", "text": "<instruction: assess each EVENT_TYPE, return JSON only>" }
{ "type": "input_video", "input_video": { "data": "<RAW base64>", "format": "mp4" } }
```

There is **no `data:` URI** and **no `video_url`** — both would break this build. The video LLM call
inherits the main endpoint/model unless overridden (see config).

## Result shape

```jsonc
{
  "clip": { "detection_id": 123, "video_id": 7, "camera": "gunnolab-test",
            "detected_at": "2026-05-28T14:03:11+07:00" },
  "video_url": "http://<host>/videos/1/<ts>.mp4",   // the download URL the POC fetched
  "model": "google/gemma-4-26B-A4B-it-qat-q4_0-gguf:Q4_0",
  "people_count": 2,
  "description": "<short scene description>",
  "events": [
    { "type": "loitering", "present": false, "confidence": 0.2, "reason": "<short>" }
    // ... one entry per assessed event type
  ],
  "note": "Best-effort visual inference from a local video model; confirm before acting."
}
```

If the model's reply is not valid JSON with an `events` list, `events` is `[]` and the truncated raw
text (≤1500 chars) is returned under `raw` for debugging.

### Event types

`EVENT_TYPES = loitering, running, crowd_gathering, fall, fighting`. The model is asked to assess **each**
and emit `{type, present, confidence (0..1), reason}`. Motion-heavy events (running / fall / fighting)
are harder for a local model than crowd / loitering / people-count — always surface `confidence` and
`reason`, never overstate.

## Config (env)

| Env | Default | Purpose |
| --- | --- | --- |
| `VIDEO_LLM_BASE_URL` | inherit `LLM_BASE_URL` | Endpoint for the video call (defaults to the main server). |
| `VIDEO_LLM_MODEL` | inherit (autodetect) | Model for the video call (gemma-4 is vision/video-capable). |
| `VIDEO_LLM_MAX_TOKENS` | `900` | Max output tokens for the report (`0`/`-1`/blank/`unlimited` = no cap). |
| `VIDEO_PUBLIC_BASE_URL` | `VIDEO_BASE_URL` / `IMAGE_BASE_URL` | Download base **as reachable by this POC backend** (the POC downloads + inlines; llama.cpp does NOT fetch URLs). |
| `VIDEO_MAX_BYTES` | `67108864` (64 MB) | Guard against inlining an oversized clip. |
| `VIDEO_CONTENT_PART` | `video` | `video` = `input_video` (default). `frames` = ffmpeg → `image_url` fallback (**stub, not implemented** — raises). |

## Error modes

`analyze_video` returns a structured `{"error": ...}` instead of throwing:

- `detection_not_found` / `camera_not_resolved` / `no_clip_found` — clip resolution failed.
- `video_access_not_configured` — no download base set (`VIDEO_PUBLIC_BASE_URL` / `IMAGE_BASE_URL`).
- `video_download_failed` — HTTP error, timeout, or the clip exceeded `VIDEO_MAX_BYTES`.
- `video_model_failed` — the model/endpoint call failed. On the current build this is the likely outcome
  for a real clip (the server crashes mid-decode → `APIConnectionError`). A build lacking the
  `input_video` part would instead `400` with `unsupported content[].type`.
- `video_frames_not_implemented` — `VIDEO_CONTENT_PART=frames` was selected; the ffmpeg frame-sampling
  fallback is a placeholder and raises.

## Honest limits

- **Native video is unstable on this build** (see status note). The intended-robust path —
  frame-sampling via ffmpeg to `image_url` parts — is designed (`VIDEO_CONTENT_PART=frames`) but not
  yet built. This subagent is best-effort and may simply fail until then.
- Latency: a video call on a local model is slow (tens of seconds), and the whole clip is base64-inlined
  into one request, so RAM and context grow with clip size.
- It only adds **behavior read from footage**. It does not create new structured data — the DB still has
  no vehicles / LPR / identities / direction / map (see the data realities in
  [01-architecture.md](01-architecture.md)). A "no result" still means "not recorded", not "nobody
  matched".
