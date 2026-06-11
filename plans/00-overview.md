# smart-search — Design Overview

A **read-only MCP server** that lets an LLM answer natural-language questions (Thai + English)
about a face / video-analytics PostgreSQL database (`face_platform_test_db`).

Example questions it should handle:
- *"ผู้ชายใส่เสื้อสีเหลืองเดินเข้าประตูหน้าเวลา 9 โมง"* — a man in a yellow shirt entering the front door at 9am.
- *"มีใครมีพฤติกรรมแปลกๆในช่วงเวลานี้ของทุกวันไหม เช่น มาเดินเตร่ที่หน้ากล้องตัวเดิมเป็น pattern"* — recurring loitering at the same camera.

## Confirmed decisions

| Topic | Decision |
|---|---|
| Runtime | **Python**, official `mcp` SDK → **FastMCP** server (stdio) |
| Query approach | **Hybrid** — typed structured tools **+** a guarded read-only raw-SQL tool |
| NL understanding | **Host LLM only** — a capable MCP host (e.g. Claude) reads the Thai/English question and calls the structured tools + guarded `run_sql` directly. No embedded model / no `ask()` tool / no Ollama. |
| Read-only enforcement | **App-level guards** (read-only transactions, SELECT/WITH allowlist, statement timeout, forced row LIMIT) — no DB role changes |
| Timezone | NL times are **Asia/Bangkok (UTC+7)**; storage is UTC; output rendered Bangkok |

## Why this design

The database captures face detections with per-detection forensic + body attributes, linked to
cameras through videos. It has **no identity linkage** (`subject_id` is NULL everywhere), **no
direction/entry-exit**, **no `YELLOW` color**, and **no vector index**. So the tool is built to the
*real* schema with honest approximations rather than to the literal wording of the example prompts:

- "yellow shirt" → nearest match by **RGB distance** (with a best-effort note), since `YELLOW` isn't a stored color.
- "front door" → resolved to a **camera id** via an alias map, or fall back to `list_cameras` for disambiguation. "Walking in" reduces to "detected at that camera in a time window."
- "same person / loitering pattern" → **cosine similarity over face embeddings** (computed in-process with numpy) plus time/camera density aggregation, since there's no persistent identity.

## Document index

- [`01-database-schema.md`](./01-database-schema.md) — schema reference + **verified ground-truth** facts that drive the design.
- [`02-design.md`](./02-design.md) — architecture, module layout, dependencies, read-only guard, tool catalog, mappings, the `ask` pipeline, config, verification plan, and risks.

## Status

Design only. **No code written yet.** Implementation is gated on user approval, and the Python
virtualenv will **not** be created without explicit permission.
