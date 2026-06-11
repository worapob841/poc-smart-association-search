"""Structured, parameterized read-only query builders for the MCP tools."""

from __future__ import annotations

from . import db
from .config import get_settings
from .guard import GuardError
from .mappings import color_to_enum, resolve_camera
from .time_utils import to_bangkok

_settings = get_settings()

_KNOWN_COLORS = "BLACK, BLUE, GRAY, GREEN, ORANGE, PINK, RED, WHITE"


def _camera_unresolved(camera):
    return {
        "error": "camera_not_resolved",
        "message": f"Could not resolve camera '{camera}'. Call list_cameras to see the options.",
        "cameras": list_cameras(),
    }


def list_cameras() -> list[dict]:
    sql = """
        SELECT c.id, c.title, c.description, c.is_active,
               g.name AS group_name,
               count(fa.id) AS detection_count,
               min(fa.start_date) AS first_seen,
               max(fa.start_date) AS last_seen
        FROM camera c
        LEFT JOIN camera_group g ON g.id = c.camera_group_id
        LEFT JOIN video v ON v.camera_id = c.id
        LEFT JOIN face_attribute fa ON fa.video_id = v.id
        GROUP BY c.id, c.title, c.description, c.is_active, g.name
        ORDER BY c.id
    """
    return db.run_raw(sql)


def search_detections(
    camera=None, start_local=None, end_local=None,
    gender=None, min_age=None, max_age=None,
    top_color=None, bottom_color=None,
    has_glasses=None, has_hat=None, has_mask=None, has_backpack=None,
    limit=50,
) -> dict:
    notes: list[str] = []
    where: list[str] = []
    order_extra: list[str] = []
    params: dict = {}

    if camera is not None:
        cid = resolve_camera(camera)
        if cid is None:
            return _camera_unresolved(camera)
        where.append("c.id = %(camera_id)s")
        params["camera_id"] = cid

    if start_local is not None:
        where.append("fa.start_date >= %(start_utc)s")
        params["start_utc"] = to_bangkok(start_local)
    if end_local is not None:
        where.append("fa.start_date < %(end_utc)s")
        params["end_utc"] = to_bangkok(end_local)

    if gender is not None:
        where.append("fo.gender = %(gender)s")
        params["gender"] = str(gender).lower()
    if min_age is not None:
        where.append("fo.age >= %(min_age)s")
        params["min_age"] = int(min_age)
    if max_age is not None:
        where.append("fo.age <= %(max_age)s")
        params["max_age"] = int(max_age)
    if gender is not None or min_age is not None or max_age is not None:
        notes.append("gender/age is populated for only ~31% of detections; rows missing it are excluded by these filters.")

    for col, val in (("is_glasses", has_glasses), ("is_hat", has_hat),
                     ("is_mask", has_mask), ("is_backpack", has_backpack)):
        if val is not None:
            where.append(f"fo.{col} = %({col})s")
            params[col] = bool(val)

    def handle_color(value, color_col, r, g, b):
        if value is None:
            return
        kind, mapped = color_to_enum(value)
        if kind == "enum":
            key = f"{color_col}_enum"
            where.append(f"b.{color_col} = %({key})s")
            params[key] = mapped
        elif kind == "rgb":
            rr, gg, bb = mapped
            where.append(f"b.{color_col} <> '-'")
            where.append(f"b.{r} ~ '^-?[0-9]+$'")
            order_extra.append(
                f"sqrt(power(NULLIF(b.{r},'-')::int - {rr},2)"
                f"+power(b.{g} - {gg},2)+power(b.{b} - {bb},2))"
            )
            notes.append(
                f"No stored color matches '{value}'; ranked by RGB distance to {mapped}. "
                f"Approximate — stored clothing RGB is dark/desaturated."
            )
        else:
            notes.append(f"Unrecognized color '{value}'; ignored. Known colors: {_KNOWN_COLORS}.")

    handle_color(top_color, "top_color", "top_r", "top_g", "top_b")
    handle_color(bottom_color, "bottom_color", "bottom_r", "bottom_g", "bottom_b")

    if order_extra:
        order_by = "ORDER BY " + ", ".join(f"{e} ASC" for e in order_extra)
    else:
        order_by = "ORDER BY fa.start_date DESC"

    where_sql = ("WHERE " + " AND ".join(where)) if where else ""
    params["limit"] = min(int(limit), _settings.max_rows)

    sql = f"""
        SELECT fa.id AS detection_id, c.title AS camera,
               fa.start_date AS detected_at,
               fo.gender, fo.age,
               b.top_color, b.bottom_color,
               fo.is_glasses, fo.is_hat, fo.is_mask, fo.is_backpack,
               fa.prob, fa.face_path, b.body_path
        FROM face_attribute fa
        JOIN video v ON v.id = fa.video_id
        JOIN camera c ON c.id = v.camera_id
        LEFT JOIN forensic_attribute fo ON fo.face_attribute_id = fa.id
        LEFT JOIN body_attribute b ON b.face_attribute_id = fa.id
        {where_sql}
        {order_by}
        LIMIT %(limit)s
    """
    rows = db.run_raw(sql, params)
    return {"count": len(rows), "results": rows, "notes": notes}


def find_loitering(camera=None, start_local=None, end_local=None, bucket_minutes=10, min_count=5) -> dict:
    where: list[str] = []
    params: dict = {"bucket_sec": int(bucket_minutes) * 60, "min_count": int(min_count)}

    if camera is not None:
        cid = resolve_camera(camera)
        if cid is None:
            return _camera_unresolved(camera)
        where.append("c.id = %(camera_id)s")
        params["camera_id"] = cid
    if start_local is not None:
        where.append("fa.start_date >= %(start_utc)s")
        params["start_utc"] = to_bangkok(start_local)
    if end_local is not None:
        where.append("fa.start_date < %(end_utc)s")
        params["end_utc"] = to_bangkok(end_local)

    where_sql = ("WHERE " + " AND ".join(where)) if where else ""
    params["limit"] = _settings.max_rows

    sql = f"""
        SELECT c.title AS camera,
               to_timestamp(floor(extract(epoch FROM fa.start_date)/%(bucket_sec)s)*%(bucket_sec)s) AS bucket_start,
               count(*) AS detections
        FROM face_attribute fa
        JOIN video v ON v.id = fa.video_id
        JOIN camera c ON c.id = v.camera_id
        {where_sql}
        GROUP BY c.title, 2
        HAVING count(*) >= %(min_count)s
        ORDER BY detections DESC, bucket_start
        LIMIT %(limit)s
    """
    rows = db.run_raw(sql, params)
    return {
        "bucket_minutes": int(bucket_minutes),
        "min_count": int(min_count),
        "count": len(rows),
        "results": rows,
        "note": "Density proxy: many detections in a window at one camera (no persistent identity).",
    }


def get_detection(detection_id, include_embedding=False) -> dict:
    emb = ", fa.embedding" if include_embedding else ""
    sql = f"""
        SELECT fa.id AS detection_id, c.id AS camera_id, c.title AS camera,
               fa.start_date AS detected_at, fa.end_date AS detected_until,
               fa.frame_index, fa.x, fa.y, fa.w, fa.h, fa.prob,
               fa.face_path, b.body_path,
               fo.gender, fo.age, fo.is_glasses, fo.is_hat, fo.is_mask, fo.is_backpack,
               b.top_color, b.top_r, b.top_g, b.top_b,
               b.bottom_color, b.bottom_r, b.bottom_g, b.bottom_b,
               v.id AS video_id, v.start_date AS video_start, v.end_date AS video_end, v.video_path{emb}
        FROM face_attribute fa
        JOIN video v ON v.id = fa.video_id
        JOIN camera c ON c.id = v.camera_id
        LEFT JOIN forensic_attribute fo ON fo.face_attribute_id = fa.id
        LEFT JOIN body_attribute b ON b.face_attribute_id = fa.id
        WHERE fa.id = %(id)s
    """
    rows = db.run_raw(sql, {"id": int(detection_id)})
    if not rows:
        return {"error": "not_found", "detection_id": int(detection_id)}
    return rows[0]


def run_sql(sql, max_rows=None) -> dict:
    cap = min(int(max_rows), _settings.max_rows) if max_rows else _settings.max_rows
    try:
        rows = db.guarded_query(sql, max_rows=cap)
    except GuardError as e:
        return {"error": "rejected", "message": str(e)}
    columns = list(rows[0].keys()) if rows else []
    return {"columns": columns, "rows": rows, "row_count": len(rows), "capped": len(rows) >= cap}
