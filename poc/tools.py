"""Tool registry for the POC: thin adapters over the existing read-only smart_search data layer.

Each tool maps 1:1 to an MCP tool. dispatch() coerces JSON args, runs the function, and enriches
results with image paths so the UI can show thumbnails. Nothing here writes to the DB.
"""

from __future__ import annotations

from smart_search import catalog, db, embeddings, queries

import images
import video

# name -> {fn, desc, args: {arg_name: type}}
TOOLS: dict[str, dict] = {
    "describe_schema": {
        "fn": lambda: catalog.describe_schema(),
        "desc": "Schema + data realities. Call when unsure what data exists, or before run_sql.",
        "args": {},
    },
    "list_cameras": {
        "fn": lambda: {"cameras": queries.list_cameras()},
        "desc": "List cameras with detection counts and first/last-seen (Bangkok). Use to resolve vague locations.",
        "args": {},
    },
    "search_detections": {
        "fn": queries.search_detections,
        "desc": "Search face detections by attributes/time/camera. Times 'YYYY-MM-DD HH:MM' (Bangkok). "
                "gender 'male'/'female'. Colors accept Thai/English; yellow -> nearest color (flagged).",
        "args": {
            "camera": "str", "start_local": "str", "end_local": "str",
            "gender": "str", "min_age": "int", "max_age": "int",
            "top_color": "str", "bottom_color": "str",
            "has_glasses": "bool", "has_hat": "bool", "has_mask": "bool", "has_backpack": "bool",
            "limit": "int",
        },
    },
    "find_loitering": {
        "fn": queries.find_loitering,
        "desc": "Busy time-buckets per camera (loitering/crowding proxy). bucket_minutes default 10, min_count default 5.",
        "args": {"camera": "str", "start_local": "str", "end_local": "str",
                 "bucket_minutes": "int", "min_count": "int"},
    },
    "get_detection": {
        "fn": queries.get_detection,
        "desc": "Full detail for one detection id (attributes, colors, paths, camera, times).",
        "args": {"detection_id": "int"},
    },
    "find_similar_faces": {
        "fn": embeddings.find_similar_faces,
        "desc": "Find detections whose face looks similar to a given detection_id (approximate 'same person').",
        "args": {"detection_id": "int", "similarity_threshold": "float", "limit": "int",
                 "camera": "str", "start_local": "str", "end_local": "str"},
    },
    "find_recurring_faces": {
        "fn": embeddings.find_recurring_faces,
        "desc": "Cluster similar faces in a window to find people who recur. min_occurrences default 3.",
        "args": {"camera": "str", "start_local": "str", "end_local": "str",
                 "similarity_threshold": "float", "min_occurrences": "int"},
    },
    "run_sql": {
        "fn": queries.run_sql,
        "desc": "Run ONE read-only SELECT/WITH query (guarded, row-capped, Bangkok tz). Call describe_schema first.",
        "args": {"sql": "str", "max_rows": "int"},
    },
    "analyze_video": {
        "fn": video.analyze_video,
        "desc": "Watch the actual CCTV clip for a detection (or camera+time) and detect events "
                "(loitering/running/crowd/fall/fighting) with confidence. Use for behavior / "
                "'what happened in the video' questions. Best-effort visual inference.",
        "args": {"detection_id": "int", "camera": "str", "start_local": "str", "end_local": "str",
                 "question": "str"},
    },
}


# Native function-calling schemas (OpenAI format) for llama.cpp's --jinja tool support.
# These mirror the TOOLS registry above; descriptions + enums steer gemma-4 to call them well.
# Times are 'YYYY-MM-DD HH:MM' (Asia/Bangkok). gender is lowercased; colors are the 8 stored
# uppercase values (there is NO yellow/purple/brown — map those to the nearest stored color).
_GENDERS = ["male", "female"]
_COLORS = ["BLACK", "BLUE", "GRAY", "GREEN", "ORANGE", "PINK", "RED", "WHITE"]
_TIME_DESC = "Local time 'YYYY-MM-DD HH:MM' (Asia/Bangkok)."

OPENAI_TOOLS: list[dict] = [
    {
        "type": "function",
        "function": {
            "name": "describe_schema",
            "description": "Return the database schema and data realities. Call when unsure what "
                           "data exists, or before run_sql.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_cameras",
            "description": "List cameras with detection counts and first/last-seen (Bangkok). Use "
                           "to resolve vague locations to a real camera name.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_detections",
            "description": "Search face detections by attributes / time window / camera. Returns "
                           "rows with detection ids. gender/age are recorded on only ~31% of "
                           "detections; rows missing a filtered attribute are excluded.",
            "parameters": {
                "type": "object",
                "properties": {
                    "camera": {"type": "string", "description": "Camera name; resolve via list_cameras if vague."},
                    "start_local": {"type": "string", "description": "Window start. " + _TIME_DESC},
                    "end_local": {"type": "string", "description": "Window end. " + _TIME_DESC},
                    "gender": {"type": "string", "enum": _GENDERS},
                    "min_age": {"type": "integer"},
                    "max_age": {"type": "integer"},
                    "top_color": {"type": "string", "enum": _COLORS,
                                  "description": "Upper-garment color (stored value)."},
                    "bottom_color": {"type": "string", "enum": _COLORS,
                                     "description": "Lower-garment color (stored value)."},
                    "has_glasses": {"type": "boolean"},
                    "has_hat": {"type": "boolean"},
                    "has_mask": {"type": "boolean"},
                    "has_backpack": {"type": "boolean"},
                    "limit": {"type": "integer", "description": "Max rows to return."},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "find_loitering",
            "description": "Busy time-buckets per camera (a loitering / crowding proxy by detection "
                           "density). Not true behavior detection — use analyze_video for that.",
            "parameters": {
                "type": "object",
                "properties": {
                    "camera": {"type": "string"},
                    "start_local": {"type": "string", "description": _TIME_DESC},
                    "end_local": {"type": "string", "description": _TIME_DESC},
                    "bucket_minutes": {"type": "integer", "description": "Bucket size in minutes (default 10)."},
                    "min_count": {"type": "integer", "description": "Min detections per bucket to report (default 5)."},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_detection",
            "description": "Full detail for one detection id: attributes, garment colors, image/video "
                           "paths, camera and timestamps.",
            "parameters": {
                "type": "object",
                "properties": {
                    "detection_id": {"type": "integer", "description": "The detection id."},
                },
                "required": ["detection_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "find_similar_faces",
            "description": "Find detections whose face looks similar to a given detection_id "
                           "(approximate 'same person' by face embedding). There is no real identity "
                           "in the data.",
            "parameters": {
                "type": "object",
                "properties": {
                    "detection_id": {"type": "integer", "description": "Reference detection id."},
                    "similarity_threshold": {"type": "number", "description": "0..1 cosine cutoff (higher = stricter)."},
                    "limit": {"type": "integer", "description": "Max matches (default 20)."},
                    "camera": {"type": "string", "description": "Restrict matches to this camera."},
                    "start_local": {"type": "string", "description": _TIME_DESC},
                    "end_local": {"type": "string", "description": _TIME_DESC},
                },
                "required": ["detection_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "find_recurring_faces",
            "description": "Cluster similar faces within a window to find people who recur across "
                           "time/cameras (approximate, by face embedding).",
            "parameters": {
                "type": "object",
                "properties": {
                    "camera": {"type": "string"},
                    "start_local": {"type": "string", "description": _TIME_DESC},
                    "end_local": {"type": "string", "description": _TIME_DESC},
                    "similarity_threshold": {"type": "number", "description": "0..1 cosine cutoff."},
                    "min_occurrences": {"type": "integer", "description": "Min appearances to count as recurring (default 3)."},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "run_sql",
            "description": "Run ONE read-only SELECT/WITH query (guarded, row-capped, Bangkok tz). "
                           "Use only when the structured tools cannot express the question; call "
                           "describe_schema first to learn the schema.",
            "parameters": {
                "type": "object",
                "properties": {
                    "sql": {"type": "string", "description": "A single read-only SELECT or WITH statement."},
                    "max_rows": {"type": "integer", "description": "Optional row cap."},
                },
                "required": ["sql"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "analyze_video",
            "description": "Watch the actual CCTV clip for a detection (or camera + time) and detect "
                           "events (loitering / running / crowd / fall / fighting) with confidence. "
                           "Use for behavior / 'what happened in the video' questions. Best-effort "
                           "visual inference — report confidence, do not overstate.",
            "parameters": {
                "type": "object",
                "properties": {
                    "detection_id": {"type": "integer", "description": "Detection id whose clip to watch."},
                    "camera": {"type": "string", "description": "Camera name (if no detection_id)."},
                    "start_local": {"type": "string", "description": _TIME_DESC},
                    "end_local": {"type": "string", "description": _TIME_DESC},
                    "question": {"type": "string", "description": "Optional free-text focus for the "
                                 "video agent, e.g. 'is the person carrying a bag?', 'describe the "
                                 "person in red', 'which direction did they walk?'. Answered in an "
                                 "'answer' field IN ADDITION to the standard events; omit it for a "
                                 "general 'what happened in the clip' pass."},
                },
            },
        },
    },
]


def tools_doc() -> str:
    """Compact tool list for the system prompt."""
    lines = []
    for name, spec in TOOLS.items():
        args = ", ".join(f"{k}:{t}" for k, t in spec["args"].items()) or "(no args)"
        lines.append(f"- {name}({args}) — {spec['desc']}")
    return "\n".join(lines)


def _coerce(value, typ):
    if value is None:
        return None
    if typ == "int":
        return int(value)
    if typ == "float":
        return float(value)
    if typ == "bool":
        if isinstance(value, bool):
            return value
        return str(value).strip().lower() in ("true", "1", "yes", "y", "ใช่", "มี")
    return str(value)


def _coerce_args(spec_args: dict, args: dict) -> dict:
    out = {}
    for k, v in (args or {}).items():
        if k in spec_args and v is not None and v != "":
            try:
                out[k] = _coerce(v, spec_args[k])
            except (ValueError, TypeError):
                out[k] = v  # let the underlying function complain if truly invalid
    return out


def _face_paths_for(ids) -> dict:
    ids = [int(i) for i in ids if i is not None]
    if not ids:
        return {}
    rows = db.run_raw("SELECT id, face_path FROM face_attribute WHERE id = ANY(%(ids)s)", {"ids": ids})
    return {r["id"]: r.get("face_path") for r in rows}


def _enrich_images(name: str, result):
    """find_similar/find_recurring return ids without face_path; attach face_path (for any
    consumer) and a resolved face_url / sample_face_urls (via images.to_url) so the model can
    reference specific faces. URL fields are omitted when to_url returns None (IMAGE_BASE_URL unset)."""
    if not isinstance(result, dict):
        return
    if name == "find_similar_faces":
        rows = result.get("results") or []
        fp = _face_paths_for([r.get("detection_id") for r in rows])
        for r in rows:
            path = fp.get(r.get("detection_id"))
            r["face_path"] = path
            url = images.to_url(path)
            if url:
                r["face_url"] = url
    elif name == "get_detection" and result.get("detection_id") is not None:
        # get_detection already carries face_path/body_path/video_path (no extra DB lookup); resolve
        # them so the model has absolute URLs to render the face/body crop and play the clip.
        face_url = images.to_url(result.get("face_path"))
        if face_url:
            result["face_url"] = face_url
        body_url = images.to_url(result.get("body_path"))
        if body_url:
            result["body_url"] = body_url
        # Clip URL via the video base (VIDEO_PUBLIC_BASE_URL) with its ://-/.. traversal guard.
        video_url = video._clip_url(result.get("video_path"))
        if video_url:
            result["video_url"] = video_url
    elif name == "find_recurring_faces":
        clusters = result.get("clusters") or []
        all_ids = [i for cl in clusters for i in (cl.get("detection_ids") or [])[:3]]
        fp = _face_paths_for(all_ids)
        for cl in clusters:
            paths = [fp.get(i) for i in (cl.get("detection_ids") or [])[:3] if fp.get(i)]
            cl["sample_face_paths"] = paths
            urls = [images.to_url(p) for p in paths]
            urls = [u for u in urls if u]
            if urls:
                cl["sample_face_urls"] = urls


def dispatch(name: str, args: dict):
    spec = TOOLS.get(name)
    if not spec:
        return {"error": "unknown_tool", "message": name, "available": list(TOOLS)}
    coerced = _coerce_args(spec["args"], args)
    try:
        result = spec["fn"](**coerced)
    except Exception as e:  # keep the agent loop alive; surface the error to the model
        return {"error": "tool_failed", "tool": name, "message": f"{type(e).__name__}: {e}"}
    _enrich_images(name, result)
    return result


def _caption(row: dict) -> str:
    bits = []
    if row.get("detection_id") is not None:
        bits.append(f"#{row['detection_id']}")
    if row.get("camera"):
        bits.append(str(row["camera"]))
    if row.get("detected_at"):
        bits.append(str(row["detected_at"])[:16])
    if row.get("similarity") is not None:
        bits.append(f"sim {row['similarity']}")
    return " · ".join(bits)


def images_from_result(result, limit: int = 12) -> list[dict]:
    """Flatten any image paths in a tool result into [{url, caption}] for the gallery."""
    out, seen = [], set()

    def add(path, caption):
        url = images.to_url(path)
        if url and url not in seen:
            seen.add(url)
            out.append({"url": url, "caption": caption})

    if isinstance(result, dict):
        if result.get("face_path") and result.get("detection_id") is not None:
            add(result["face_path"], _caption(result))
        for row in result.get("results") or []:
            add(row.get("face_path"), _caption(row))
        for cl in result.get("clusters") or []:
            cap = f"x{cl.get('occurrences')} · {', '.join(cl.get('cameras') or [])}"
            for fp in cl.get("sample_face_paths") or []:
                add(fp, cap)
    return out[:limit]
