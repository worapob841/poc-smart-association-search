"""Embedding-based heuristics: 'same person' similarity and recurrence clustering.

There is no persistent identity in the data (subject_id is NULL), so these compute cosine
similarity over face_attribute.embedding (float8[512]) in-process with numpy.
"""

from __future__ import annotations

import numpy as np

from . import db
from .config import get_settings
from .mappings import resolve_camera
from .time_utils import to_bangkok

_settings = get_settings()

# Embedding reads transfer float8[512] arrays; fetch in binary with a longer timeout
# than the default query guard (these are trusted internal analytic reads).
_EMB_TIMEOUT_MS = 30000


def _fetch_candidates(camera=None, start_local=None, end_local=None) -> list[dict]:
    where = ["fa.embedding IS NOT NULL"]
    params: dict = {}
    if camera is not None:
        cid = resolve_camera(camera)
        if cid is not None:
            where.append("c.id = %(camera_id)s")
            params["camera_id"] = cid
    if start_local is not None:
        where.append("fa.start_date >= %(start_utc)s")
        params["start_utc"] = to_bangkok(start_local)
    if end_local is not None:
        where.append("fa.start_date < %(end_utc)s")
        params["end_utc"] = to_bangkok(end_local)
    sql = f"""
        SELECT fa.id AS detection_id, c.title AS camera,
               fa.start_date AS detected_at, fa.embedding
        FROM face_attribute fa
        JOIN video v ON v.id = fa.video_id
        JOIN camera c ON c.id = v.camera_id
        WHERE {" AND ".join(where)}
        ORDER BY fa.start_date
    """
    return db.run_raw(sql, params, binary=True, timeout_ms=_EMB_TIMEOUT_MS)


def find_similar_faces(detection_id, similarity_threshold=None, limit=20,
                       camera=None, start_local=None, end_local=None) -> dict:
    threshold = _settings.similarity_threshold if similarity_threshold is None else float(similarity_threshold)
    ref_rows = db.run_raw("SELECT embedding FROM face_attribute WHERE id = %(id)s",
                          {"id": int(detection_id)}, binary=True, timeout_ms=_EMB_TIMEOUT_MS)
    if not ref_rows or ref_rows[0].get("embedding") is None:
        return {"error": "no_embedding", "detection_id": int(detection_id)}
    ref = np.asarray(ref_rows[0]["embedding"], dtype=np.float64)
    ref_norm = float(np.linalg.norm(ref))
    if ref_norm == 0:
        return {"error": "zero_embedding", "detection_id": int(detection_id)}

    candidates = _fetch_candidates(camera, start_local, end_local)
    matches = []
    for c in candidates:
        if c["detection_id"] == int(detection_id):
            continue
        emb = c.get("embedding")
        if not emb or len(emb) != len(ref):
            continue
        vec = np.asarray(emb, dtype=np.float64)
        n = float(np.linalg.norm(vec))
        if n == 0:
            continue
        sim = float(vec @ ref) / (n * ref_norm)
        if sim >= threshold:
            matches.append({
                "detection_id": c["detection_id"],
                "camera": c["camera"],
                "detected_at": c["detected_at"],
                "similarity": round(sim, 4),
            })
    matches.sort(key=lambda m: m["similarity"], reverse=True)
    return {
        "reference_id": int(detection_id),
        "threshold": threshold,
        "count": len(matches),
        "results": matches[: int(limit)],
        "note": "Heuristic 'same person' via face-embedding cosine similarity (no persistent subject_id in data).",
    }


def find_recurring_faces(camera=None, start_local=None, end_local=None,
                         similarity_threshold=None, min_occurrences=3) -> dict:
    threshold = _settings.similarity_threshold if similarity_threshold is None else float(similarity_threshold)
    candidates = [c for c in _fetch_candidates(camera, start_local, end_local)
                  if c.get("embedding") and len(c["embedding"]) > 0]
    if not candidates:
        return {"count": 0, "clusters": [], "note": "No embeddings found in range."}

    M = np.asarray([c["embedding"] for c in candidates], dtype=np.float64)
    norms = np.linalg.norm(M, axis=1, keepdims=True)
    norms[norms == 0] = 1.0
    Mn = M / norms

    n = len(candidates)
    assigned = [False] * n
    clusters: list[list[int]] = []
    for i in range(n):
        if assigned[i]:
            continue
        sims = Mn @ Mn[i]
        members = [j for j in range(n) if not assigned[j] and sims[j] >= threshold]
        for j in members:
            assigned[j] = True
        clusters.append(members)

    result = []
    for members in clusters:
        if len(members) < int(min_occurrences):
            continue
        times = sorted(candidates[j]["detected_at"] for j in members)
        cams = sorted({candidates[j]["camera"] for j in members})
        result.append({
            "occurrences": len(members),
            "cameras": cams,
            "first_seen": times[0],
            "last_seen": times[-1],
            "detection_ids": [candidates[j]["detection_id"] for j in members],
        })
    result.sort(key=lambda r: r["occurrences"], reverse=True)
    return {
        "threshold": threshold,
        "min_occurrences": int(min_occurrences),
        "count": len(result),
        "clusters": result,
        "note": "Heuristic recurring-person detection via embedding cosine clustering (no persistent identity in data).",
    }
