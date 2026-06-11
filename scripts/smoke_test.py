"""Smoke test: exercise every tool against the live DB (read-only). Run:

    .venv/bin/python scripts/smoke_test.py
"""

import json

from smart_search import catalog, db, embeddings, queries


def show(title, obj, maxlen=700):
    s = json.dumps(obj, ensure_ascii=False, default=str)
    if len(s) > maxlen:
        s = s[:maxlen] + " …(truncated)"
    print(f"\n## {title}\n{s}")


# 1. cameras
show("list_cameras", queries.list_cameras())

# 2. male + orange top, cam1, 26 May (Bangkok)
show("search male+orange (cam1, 26 May)", queries.search_detections(
    camera="gunnolab-test", gender="male", top_color="ส้ม",
    start_local="2026-05-26 00:00", end_local="2026-05-27 00:00", limit=5))

# 3. yellow -> RGB fallback
show("search yellow (RGB fallback)", queries.search_detections(
    top_color="เหลือง", start_local="2026-05-26 00:00", end_local="2026-05-27 00:00", limit=3))

# 4. loitering
show("find_loitering (cam1, 26 May)", queries.find_loitering(
    camera=1, start_local="2026-05-26 00:00", end_local="2026-05-27 00:00",
    bucket_minutes=10, min_count=3))

# 5. get_detection + find_similar_faces (use a real id)
first = queries.run_sql("SELECT id FROM face_attribute WHERE embedding IS NOT NULL ORDER BY id LIMIT 1")
fid = first["rows"][0]["id"]
show(f"get_detection({fid})", queries.get_detection(fid))
show(f"find_similar_faces({fid})", embeddings.find_similar_faces(fid, similarity_threshold=0.6, limit=3))

# 6. recurring faces (small window to keep it quick)
show("find_recurring_faces (cam1, 26 May)", {
    k: v for k, v in embeddings.find_recurring_faces(
        camera=1, start_local="2026-05-26 00:00", end_local="2026-05-27 00:00",
        similarity_threshold=0.7, min_occurrences=3).items() if k != "clusters"})

# 7. run_sql: count, cap, and rejections
show("run_sql count", queries.run_sql("SELECT count(*) AS n FROM face_attribute"))
capped = queries.run_sql("SELECT * FROM face_attribute", max_rows=5)
show("run_sql SELECT * capped", {"row_count": capped["row_count"], "capped": capped["capped"]})
show("run_sql DELETE (reject)", queries.run_sql("DELETE FROM video"))
show("run_sql multi-stmt (reject)", queries.run_sql("SELECT 1; DROP TABLE video"))
show("run_sql action='DELETE' (allowed)", queries.run_sql(
    "SELECT count(*) AS n FROM user_action_log WHERE action = 'DELETE'"))

# 8. schema catalog sanity
show("describe_schema keys", list(catalog.describe_schema().keys()))

db.close_pool()
print("\nALL SMOKE CHECKS RAN")
