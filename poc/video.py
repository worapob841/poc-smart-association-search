"""Video subagent: native-video event detection via llama.cpp `llama-server`.

Resolves the clip for a detection (or camera+time), then hands the ACTUAL video to the gemma-4
model (vision+video capable). Unlike vLLM, llama.cpp does not fetch remote media URLs, so we
download the clip ourselves and inline it as a base64 `data:` URI content part. The exact
content-part shape llama.cpp expects for video is best-effort — confirm it against your running
llama-server build (see CONTENT_PART_KIND below). An image-frame fallback is stubbed but NOT yet
implemented.

Returns structured event findings. Best-effort: a local model watching CCTV is slow and
approximate — report confidence, never overstate.
"""

from __future__ import annotations

import base64
import os
import urllib.request

from smart_search import db, queries
from smart_search.mappings import resolve_camera
from smart_search.time_utils import to_bangkok

import llm

EVENT_TYPES = ["loitering", "running", "crowd_gathering", "fall", "fighting"]

# How we inline the clip to llama.cpp. "video" = a single `video_url` data-URI part (the native
# path for gemma-4 video on llama.cpp builds that support it). "frames" would use an ffmpeg → N
# image_url fallback in _frame_content_parts(), which is NOT yet implemented.
# NOTE: the precise content-part shape is best-effort — confirm it against your llama-server build.
CONTENT_PART_KIND = os.environ.get("VIDEO_CONTENT_PART", "video").strip().lower()

# Guard against base64-inlining an enormous clip into one request (RAM + context blow-up).
_MAX_CLIP_BYTES = int(os.environ.get("VIDEO_MAX_BYTES", str(64 * 1024 * 1024)))

_SYSTEM = (
    "You are a CCTV video analyst. You watch a short clip and report observable behavior. "
    "Be honest and calibrated: only mark an event present if the footage actually shows it; "
    "otherwise present=false. Reply in the user's language (default Thai)."
)

# input_video `format` (UI type allows mp4|ogg|auto). The server reads only `data`, so format is
# advisory; default unknown extensions to "auto".
_FMT_BY_EXT = {".mp4": "mp4", ".m4v": "mp4", ".ogg": "ogg", ".ogv": "ogg"}


def _video_public_base() -> str:
    # URL of the clips AS REACHABLE BY THIS POC BACKEND (we download the bytes, then inline them).
    return (os.environ.get("VIDEO_PUBLIC_BASE_URL")
            or os.environ.get("VIDEO_BASE_URL")
            or os.environ.get("IMAGE_BASE_URL", "")).strip()


def _clip_url(video_path: str) -> str | None:
    base = _video_public_base()
    if not base or not video_path:
        return None
    vp = str(video_path)
    # Defensive: clip paths come from the DB; refuse anything that could escape the configured
    # base (absolute URL / scheme / parent traversal) before we download it.
    if "://" in vp or ".." in vp:
        return None
    return base.rstrip("/") + "/" + vp.lstrip("/")


def _fmt_for(video_path: str | None) -> str:
    ext = os.path.splitext(str(video_path or ""))[1].lower()
    return _FMT_BY_EXT.get(ext, "auto")


def _fetch_clip_b64(url: str) -> str:
    """Download the clip and return RAW base64 (NO data: URI prefix). Raises on HTTP/size errors.

    llama.cpp's `input_video` content part base64-decodes the `data` value directly, so it must be
    bare base64 — a `data:video/...;base64,` prefix would corrupt the decode.
    """
    with urllib.request.urlopen(url, timeout=120) as resp:  # noqa: S310 (trusted, configured base)
        data = resp.read(_MAX_CLIP_BYTES + 1)
    if len(data) > _MAX_CLIP_BYTES:
        raise ValueError(f"clip exceeds VIDEO_MAX_BYTES ({_MAX_CLIP_BYTES} bytes)")
    return base64.b64encode(data).decode("ascii")


def _resolve_clip(detection_id, camera, start_local, end_local) -> dict:
    """Return {video_path, camera, detected_at, video_id} for a clip, or {error:...}."""
    if detection_id is not None:
        det = queries.get_detection(int(detection_id))
        if det.get("error"):
            return {"error": "detection_not_found", "detection_id": int(detection_id)}
        return {"video_path": det.get("video_path"), "camera": det.get("camera"),
                "detected_at": det.get("detected_at"), "video_id": det.get("video_id"),
                "detection_id": int(detection_id)}

    where, params = [], {}
    if camera is not None:
        cid = resolve_camera(camera)
        if cid is None:
            return {"error": "camera_not_resolved", "camera": camera}
        where.append("v.camera_id = %(cid)s")
        params["cid"] = cid
    if start_local is not None:
        where.append("v.end_date >= %(start)s")
        params["start"] = to_bangkok(start_local)
    if end_local is not None:
        where.append("v.start_date < %(end)s")
        params["end"] = to_bangkok(end_local)
    where_sql = ("WHERE " + " AND ".join(where)) if where else ""
    rows = db.run_raw(f"""
        SELECT v.id AS video_id, v.video_path, c.title AS camera, v.start_date
        FROM video v JOIN camera c ON c.id = v.camera_id
        {where_sql}
        ORDER BY v.start_date
        LIMIT 1
    """, params or None)
    if not rows:
        return {"error": "no_clip_found", "camera": camera}
    r = rows[0]
    return {"video_path": r["video_path"], "camera": r["camera"],
            "detected_at": r["start_date"], "video_id": r["video_id"]}


def _instruction(question: str | None = None) -> str:
    base = (
        "Watch the CCTV clip and return ONLY a JSON object (no prose, no code fences) of the form:\n"
        '{"people_count": <int>, "description": "<short scene description>", '
        '"events": [{"type": "<name>", "present": <true|false>, '
        '"confidence": <0..1>, "reason": "<short>"}], '
        '"answer": "<reply to the focus question below, or null if none asked>"}\n'
        f"Assess each of these event types: {', '.join(EVENT_TYPES)}."
    )
    if question and question.strip():
        base += (
            f"\nThe user specifically asks: \"{question.strip()}\". Answer it in the `answer` field, "
            "grounded ONLY in what the footage shows; if it is not visible, say so."
        )
    else:
        base += '\nNo focus question was asked: set "answer" to null.'
    return base


def _video_content_part(b64: str, fmt: str) -> dict:
    # llama.cpp native video: the `input_video` content part with RAW base64 in `data` (the server
    # base64-decodes it directly — NOT a data: URI). `format` is accepted by the official UI type
    # (mp4|ogg|auto); the server currently reads only `data`. Verified vs tools/server/server-common.cpp.
    return {"type": "input_video", "input_video": {"data": b64, "format": fmt}}


def _frame_content_parts(b64: str) -> list[dict]:
    # NOT IMPLEMENTED. A real fallback would sample N JPEG frames (ffmpeg) and inline them as
    # image_url parts. Only needed if a build lacks the input_video content part.
    raise NotImplementedError(
        "VIDEO_CONTENT_PART=frames is a placeholder — ffmpeg frame sampling is not implemented yet."
    )


def _build_messages(b64: str, fmt: str, question: str | None = None) -> list[dict]:
    parts: list[dict] = [{"type": "text", "text": _instruction(question)}]
    if CONTENT_PART_KIND == "frames":
        parts.extend(_frame_content_parts(b64))
    else:
        parts.append(_video_content_part(b64, fmt))
    return [
        {"role": "system", "content": _SYSTEM},
        {"role": "user", "content": parts},
    ]


def analyze_video(detection_id=None, camera=None, start_local=None, end_local=None,
                  question=None) -> dict:
    clip = _resolve_clip(detection_id, camera, start_local, end_local)
    if clip.get("error"):
        return clip

    video_url = _clip_url(clip.get("video_path"))
    if not video_url:
        return {"error": "video_access_not_configured",
                "message": "Set VIDEO_PUBLIC_BASE_URL (or IMAGE_BASE_URL) to a clip URL this POC "
                           "backend can download.", "video_path": clip.get("video_path")}

    try:
        clip_b64 = _fetch_clip_b64(video_url)
    except Exception as e:
        return {"error": "video_download_failed", "message": f"{type(e).__name__}: {e}",
                "video_url": video_url}

    # Default the video model/endpoint to the MAIN llama.cpp server (gemma-4 does video).
    model = llm.get_model(os.environ.get("VIDEO_LLM_MODEL"), env="VIDEO_LLM_MODEL")
    base = os.environ.get("VIDEO_LLM_BASE_URL")  # None -> llm uses LLM_BASE_URL (main endpoint)

    # Unlimited by default: reasoning is ON (gemma template thinking=1), so the model thinks before
    # emitting the JSON; a cap truncates the thoughts and leaves content empty. None -> no n_predict
    # cap (generate until EOS). Override with VIDEO_LLM_MAX_TOKENS if a hard ceiling is ever needed.
    max_tokens = llm._resolve_max_tokens(None, env="VIDEO_LLM_MAX_TOKENS", default="unlimited")
    try:
        messages = _build_messages(clip_b64, _fmt_for(clip.get("video_path")), question)
        raw = llm.chat(messages, model=model, base_url=base, max_tokens=max_tokens)
    except NotImplementedError as e:
        return {"error": "video_frames_not_implemented", "message": str(e),
                "video_url": video_url}
    except Exception as e:
        return {"error": "video_model_failed", "message": f"{type(e).__name__}: {e}",
                "video_url": video_url, "model": model,
                "hint": "Needs a vision/video-capable model on a llama-server launched with --jinja. "
                        "Video is sent as an `input_video` (raw base64) content part; a build that "
                        "lacks it will 400 with 'unsupported content[].type'."}

    parsed = llm.extract_json(raw) or {}
    events = parsed.get("events") if isinstance(parsed, dict) else None
    return {
        "clip": {k: clip.get(k) for k in ("detection_id", "video_id", "camera", "detected_at")},
        "video_url": video_url,
        "model": model,
        "question": question,
        "people_count": parsed.get("people_count") if isinstance(parsed, dict) else None,
        "description": parsed.get("description") if isinstance(parsed, dict) else None,
        "answer": parsed.get("answer") if isinstance(parsed, dict) else None,
        "events": events if isinstance(events, list) else [],
        "raw": None if isinstance(events, list) else raw[:1500],
        "note": "Best-effort visual inference from a local video model; confirm before acting.",
    }
