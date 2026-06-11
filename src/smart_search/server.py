"""FastMCP server exposing read-only, natural-language-friendly tools over the face DB.

NL understanding is done by the MCP host LLM; these tools are deterministic and read-only.
"""

from __future__ import annotations

import json

from mcp.server.fastmcp import FastMCP

from . import catalog, db, embeddings, queries

mcp = FastMCP("smart-search")


@mcp.tool()
def describe_schema() -> dict:
    """Schema reference + important data-reality notes. Call this first, especially before run_sql."""
    return catalog.describe_schema()


@mcp.resource("schema://catalog")
def schema_catalog() -> str:
    """The schema catalog as JSON."""
    return json.dumps(catalog.describe_schema(), ensure_ascii=False, indent=2)


@mcp.tool()
def list_cameras() -> list:
    """List all cameras with detection counts and first/last-seen times (Asia/Bangkok).

    Use this to disambiguate location phrases (e.g. 'front door') that don't map to a camera."""
    return queries.list_cameras()


@mcp.tool()
def search_detections(
    camera: str | None = None,
    start_local: str | None = None,
    end_local: str | None = None,
    gender: str | None = None,
    min_age: int | None = None,
    max_age: int | None = None,
    top_color: str | None = None,
    bottom_color: str | None = None,
    has_glasses: bool | None = None,
    has_hat: bool | None = None,
    has_mask: bool | None = None,
    has_backpack: bool | None = None,
    limit: int = 50,
) -> dict:
    """Search face detections by attributes, time window, and camera.

    Times are Asia/Bangkok local, e.g. '2026-05-26 09:00'. `gender` is 'male'/'female'.
    Colors accept Thai/English words; out-of-enum colors (e.g. yellow) fall back to nearest
    RGB match with a note. `camera` accepts an id, title, or alias; if unresolved the camera
    list is returned. Note: gender/age exist for only ~31% of detections.
    """
    return queries.search_detections(
        camera=camera, start_local=start_local, end_local=end_local,
        gender=gender, min_age=min_age, max_age=max_age,
        top_color=top_color, bottom_color=bottom_color,
        has_glasses=has_glasses, has_hat=has_hat, has_mask=has_mask, has_backpack=has_backpack,
        limit=limit,
    )


@mcp.tool()
def find_loitering(
    camera: str | None = None,
    start_local: str | None = None,
    end_local: str | None = None,
    bucket_minutes: int = 10,
    min_count: int = 5,
) -> dict:
    """Find busy time-buckets per camera (a loitering/crowding proxy). Times are Asia/Bangkok."""
    return queries.find_loitering(
        camera=camera, start_local=start_local, end_local=end_local,
        bucket_minutes=bucket_minutes, min_count=min_count,
    )


@mcp.tool()
def get_detection(detection_id: int, include_embedding: bool = False) -> dict:
    """Full detail for one detection: bbox, attributes, colors+RGB, paths, camera, and times."""
    return queries.get_detection(detection_id, include_embedding=include_embedding)


@mcp.tool()
def find_similar_faces(
    detection_id: int,
    similarity_threshold: float | None = None,
    limit: int = 20,
    camera: str | None = None,
    start_local: str | None = None,
    end_local: str | None = None,
) -> dict:
    """Find detections whose face embedding is similar to the given one (heuristic 'same person')."""
    return embeddings.find_similar_faces(
        detection_id, similarity_threshold=similarity_threshold, limit=limit,
        camera=camera, start_local=start_local, end_local=end_local,
    )


@mcp.tool()
def find_recurring_faces(
    camera: str | None = None,
    start_local: str | None = None,
    end_local: str | None = None,
    similarity_threshold: float | None = None,
    min_occurrences: int = 3,
) -> dict:
    """Cluster similar faces in a window to find people who recur (a by-identity pattern proxy)."""
    return embeddings.find_recurring_faces(
        camera=camera, start_local=start_local, end_local=end_local,
        similarity_threshold=similarity_threshold, min_occurrences=min_occurrences,
    )


@mcp.tool()
def run_sql(sql: str, max_rows: int | None = None) -> dict:
    """Run a guarded read-only SQL query (a single SELECT/WITH only).

    Call describe_schema first for table/column names. Results render in Asia/Bangkok and are
    row-capped; multiple statements, comments, and any writes are rejected.
    """
    return queries.run_sql(sql, max_rows=max_rows)


def main():
    try:
        mcp.run()
    finally:
        db.close_pool()


if __name__ == "__main__":
    main()
