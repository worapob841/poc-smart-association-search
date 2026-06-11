"""Schema catalog surfaced to the host LLM via describe_schema() / the schema://catalog resource."""

from __future__ import annotations


def describe_schema() -> dict:
    return {
        "overview": (
            "Face/video-analytics database. Detection path: "
            "camera -> video -> face_attribute -> (forensic_attribute 1:1, body_attribute 1:1). "
            "All timestamps are stored in UTC; this server's session timezone is Asia/Bangkok, "
            "so results render local (+07:00) and time inputs are interpreted as Bangkok local."
        ),
        "tables": {
            "camera": "id, title (English, e.g. 'gunnolab-test'), description, is_active, camera_group_id, lat, lng. 2 rows.",
            "camera_group": "id, name.",
            "video": "id, camera_id, start_date, end_date, video_path, is_process. Clip-level (~57k rows); NOT the detection time.",
            "face_attribute": "id, video_id, start_date (= when a detection happened), end_date, x,y,w,h (bbox), embedding (float8[512]), frame_index, face_path, subject_id (ALWAYS NULL), prob. 1841 rows.",
            "forensic_attribute": "id, face_attribute_id (1:1), gender ('male'/'female'), age, is_glasses, is_hat, is_backpack, is_mask. gender/age populated ~31%.",
            "body_attribute": "id, face_attribute_id (1:1), top_color, bottom_color, top_r (TEXT!), top_g, top_b, bottom_r, bottom_g, bottom_b, body_path.",
            "subject_watchlist": "id, subject_name, embedding (EMPTY string), status. Watchlist face-matching is unusable (no embeddings).",
        },
        "canonical_join": (
            "FROM face_attribute fa "
            "JOIN video v ON v.id = fa.video_id "
            "JOIN camera c ON c.id = v.camera_id "
            "LEFT JOIN forensic_attribute fo ON fo.face_attribute_id = fa.id "
            "LEFT JOIN body_attribute b ON b.face_attribute_id = fa.id"
        ),
        "color_values": ["BLACK", "BLUE", "GRAY", "GREEN", "ORANGE", "PINK", "RED", "WHITE", "-"],
        "data_realities": [
            "Detection time = face_attribute.start_date (NOT video.start_date).",
            "Count detections on face_attribute (1841 rows), never video (~57692 rows).",
            "There is NO YELLOW color; only BLACK/BLUE/GRAY/GREEN/ORANGE/PINK/RED/WHITE ('-' = unknown).",
            "top_r is stored as TEXT: cast NULLIF(top_r,'-')::int and guard with ~ '^-?[0-9]+$'.",
            "gender/age are populated for only ~31% of detections; absent != 'no match'.",
            "subject_id is NULL everywhere: there is no persistent identity. Use embedding cosine "
            "similarity (find_similar_faces / find_recurring_faces) to approximate 'the same person'.",
            "There is no entry/exit/direction; 'walking into X' can only mean 'detected at camera X in a time window'.",
        ],
        "data_window": "Detections span roughly 2026-05-26 to 2026-06-02 (Bangkok).",
        "run_sql_tips": (
            "Single read-only SELECT/WITH only. Times compare against timestamptz; the session tz is "
            "Asia/Bangkok, so a literal like TIMESTAMP '2026-05-26 09:00' is treated as Bangkok local. "
            "Prefer the structured tools (search_detections, find_loitering, ...) when they fit."
        ),
    }
