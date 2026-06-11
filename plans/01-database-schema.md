# Database Schema & Ground-Truth Findings

Database: `face_platform_test_db` @ `localhost:5432` (Postgres). Single `public` schema.
**Extensions:** only `plpgsql` — **no pgvector, no PostGIS, no pg_trgm.**
**No foreign-key constraints** — relationships are by naming convention.
All timestamps are `timestamp with time zone`, stored **UTC**. Some columns hold **Thai** text.

## Core relationship path

```
camera ──< video ──< face_attribute ──1:1── forensic_attribute   (gender, age, glasses/hat/mask/backpack)
                                  └──1:1── body_attribute        (top_color, bottom_color + RGB)
```

`subject_watchlist` is the intended identity target (`face_attribute.subject_id` → it), but **all
`subject_id` are NULL** and watchlist embeddings are empty, so identity matching is not usable.

## Tables that matter (with row counts)

### `camera` (2 rows) — English names
`id, create_date, modify_date, title, description, protocol, url, username, password, lat (text), lng (text), is_active, camera_group_id`
- id 1 `gunnolab-test` — active, group 0, "Deployment test camera", 1069 detections
- id 2 `gunnolab-ui-test` — inactive, group 1, "Added through UI for demo", 772 detections
- lat/lng are **text** (Bangkok area ≈ 13.74, 100.51)

### `camera_group` (1 row)
`id, create_date, modify_date, name, is_active` — e.g. "Demo Group"

### `video` (57,692 rows)
`id, create_date, modify_date, start_date, end_date, video_path, is_process, camera_id`
- One clip per row. **`video.start_date` is the clip start (~45s before detections)** — do NOT use it as the detection time.

### `face_attribute` (1,841 rows) — the detection table
`id, create_date, modify_date, start_date, end_date, x, y, w, h (bbox, bigint), embedding (float8[]), prob (numeric), frame_index, face_path, best_index, video_id, subject_id (bigint, ALL NULL)`
- **`start_date` = when a detection happened** (verified: all fall within `[video.start_date, video.end_date]`, none equal the clip start).
- **`embedding` is `float8[]`, dimension 512, populated 1841/1841 (100%)** — usable for cosine similarity.
- Detection range (Bangkok): **2026-05-26 05:22 → 2026-06-02 02:24**.

### `forensic_attribute` (1,837 rows, 1:1 via `face_attribute_id`)
`id, ..., gender, shirt_type, pant_type, age, is_glasses, is_hat, is_backpack, is_mask, face_attribute_id`
- `gender` ∈ {`male`,`female`}, `age` bigint — **populated for only ~570 rows (~31%)**, rest NULL.
- `shirt_type`, `pant_type` — **empty** (exist but never populated).
- booleans: is_glasses (~142 true), is_mask (~89), is_backpack (~16), is_hat (0).

### `body_attribute` (1,837 rows, 1:1 via `face_attribute_id`)
`id, ..., top_r, top_g, top_b, top_color, bottom_r, bottom_g, bottom_b, bottom_color, body_path, color_name, face_attribute_id`
- **Color enum (text):** `BLACK, BLUE, GRAY, GREEN, ORANGE, PINK, RED, WHITE`, plus `'-'` = unknown. **No `YELLOW`.**
- Distribution `top_color`: BLACK 763, `'-'` 475, GRAY 247, BLUE 185, WHITE 89, ORANGE 60, GREEN 10, RED 7, PINK 1.
- Coverage: top_color populated (≠`'-'`) **1362/1837 (74%)**, bottom_color **1044/1837 (57%)**.
- **`top_r` is `text`** (the other five RGB columns are `bigint`). Currently all-numeric, but RGB math must cast `NULLIF(top_r,'-')::int` guarded by a numeric regex.
- RGB centroids are **dark/desaturated** and channel order is uncertain (e.g. RED ≈ (22,27,53)) → RGB-based color search is approximate.

### `subject_watchlist` (2 rows) — identity targets, currently unusable
`id, ..., subject_name (Thai possible: 'ฺB','Bird'), subject_path, embedding (text, EMPTY ''), status (ACTIVE), confident_threshold, group_id`
- `embedding` is an **empty string** for both rows → no watchlist face-matching possible.

### `subject_watchlist_group` (2 rows)
`id, ..., group_name ('Thailand','China'), status`

## Other tables (context only)

- **Empty:** `person_sync, inquiry, inquiry_video, license_plate_attribute, license_plate_watchlist, vehicle_attribute, vehicle_sync, weapon_attribute, forensic_position, watermark_attribute, notification_log, notification_read_log, line_notification`.
- `config` (22 rows): `key, value, detail (Thai), default` — system thresholds (e.g. `face_distance_threshold=0.6`).
- `user_action_log` (204 rows): API audit trail.

## Verified ground-truth facts (read-only checks against the live DB)

| Check | Result | Why it matters |
|---|---|---|
| Embedding shape | `float8[]`, dim **512**, **100%** populated | similarity feature is viable; load all 1,841 into numpy |
| Detection time column | `face_attribute.start_date` (within clip bounds, ≠ clip start) | anchor all time queries + counts here |
| Counts per camera | cam1=1069, cam2=772 | sanity baseline |
| gender/age coverage | ~31% (570/1837) | report coverage; NULL ≠ "no match" |
| color coverage | top 74%, bottom 57%; **no YELLOW** | enum match + RGB fallback both needed |
| `top_r` type | **`text`** (not bigint) | cast + numeric-guard in RGB fallback |
| `subject_id` | all NULL | no identity join → cosine heuristic only |
| `subject_watchlist.embedding` | empty `''` | watchlist matching out of scope |
| Read-only transaction | `UPDATE` → `ReadOnlySqlTransaction` error | server-side guard works |
| `statement_timeout` | `pg_sleep(2)` @ 200ms → `QueryCanceled` | timeout guard works |
| Ollama endpoints | `192.168.1.201:11434` & `localhost:11434` unreachable now | `ask` must degrade gracefully; host is env-driven |

## Key implications

1. Person attributes are plain columns → direct SQL predicates (`gender='male' AND age>25`).
2. Time + location come from `face_attribute.start_date` + `video.camera_id`; convert Bangkok↔UTC.
3. "Same person" is **embedding cosine similarity in app code**, not an identity join.
4. "Loitering / pattern" = detection **density per camera per time bucket** (+ optional embedding clustering).
5. Always count on `face_attribute` (1,841), never `video` (57,692).
