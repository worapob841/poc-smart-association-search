# Storage volumes ↔ DB (and how to serve them read-only)

How the face-platform Docker volumes relate to this database, and how to expose the ones the POC needs
**read-only** — over HTTP, SSH-forwarded to this machine — for face/body thumbnails and for clip
download by the video tool. Everything here is read-only from the DB; the exact on-disk layout is
confirmed by [`../../scripts/remote_volume_inventory.sh`](../../scripts/remote_volume_inventory.sh).

See also [`01-architecture.md`](01-architecture.md) for where this sits in the system, and
[`03-video-understanding.md`](03-video-understanding.md) for how a downloaded clip is fed to the model.

## Mapping

| Volume | DB column | Stored value | Used by |
|---|---|---|---|
| `face-platform_face-platform-faces` | `face_attribute.face_path` | `faces/<dir>/<id>.jpg` | POC thumbnails (face crops, ~1,841) |
| `face-platform_face-platform-bodies` | `body_attribute.body_path` | `bodies/<dir>/<id>.jpg` | POC thumbnails (body crops, ~1,841) |
| `face-platform_face-platform-videos` | `video.video_path` | `videos/<camId>/<ts>.mp4` | `analyze_video` clip download |
| `face-platform_face-platform-uploads` | — | — | upstream platform, not in this DB |
| `face-platform_face-platform-search-uploads` | — | — | upstream platform, not in this DB |
| `face-platform_face-platform-search-storage` | — | — | upstream platform, not in this DB |

Other path columns exist but their tables are **empty**, so no files are referenced:
`license_plate_watchlist.license_path` (no LPR data), `weapon_attribute.image_path` (no weapon data).
`subject_watchlist.subject_path` uses a leading slash (`/faces/...`) but the watchlist is unusable
(empty embeddings). The URL mapping in `poc/images.py` strips a leading slash, so either form resolves.

## Key facts

- A Docker volume is a **directory, not a port** — you can't "port-forward a volume". You serve its
  contents over **read-only HTTP** (a GET-only file server) and SSH-forward *that* port.
- The POC only needs **faces, bodies, videos**. The other three volumes are unrelated to this DB.
- Stored paths keep their prefix (`faces/…`, `bodies/…`, `videos/…`), so the **serve root must expose
  `faces/`, `bodies/`, `videos/` as sibling dirs** — one server covers all three under one base URL.
- **Thumbnails are pulled by the browser; clips are pulled by the POC backend.** Both run on this
  machine, so a single SSH-forwarded `http://localhost:8081/` base works for both.

## How the two consumers use the served files

- **Thumbnails (faces/bodies).** `IMAGE_BASE_URL` is the base for `poc/images.py:to_url(path)` =
  `IMAGE_BASE_URL + path`. `poc/tools.py:_enrich_images` uses it to add `face_url`
  (`find_similar_faces` rows) and `sample_face_urls` (`find_recurring_faces` clusters, ≤3). The model
  builds the face grid HTML from those URLs and the React frontend's **browser** loads them. If
  `IMAGE_BASE_URL` is **unset, thumbnails are disabled** and the app still works.
- **Clips (videos).** `analyze_video` (`poc/video.py`) builds a download URL from
  `VIDEO_PUBLIC_BASE_URL` (which **defaults to `IMAGE_BASE_URL`**), then the **POC backend itself
  downloads the clip** and inlines the bytes as **raw base64** into an `input_video` content part.
  `llama.cpp` does **not** fetch remote media URLs, so `VIDEO_PUBLIC_BASE_URL` is purely the
  *download base reachable by this backend* — not a URL handed to the model. See
  [`03-video-understanding.md`](03-video-understanding.md).

## Serve read-only on the volume host

Run **on the host with the volumes** (mounts are `:ro`, server is GET-only — nothing can be modified):

```bash
docker run --rm -p 8081:8081 \
  -v face-platform_face-platform-faces:/srv/faces:ro \
  -v face-platform_face-platform-bodies:/srv/bodies:ro \
  -v face-platform_face-platform-videos:/srv/videos:ro \
  -w /srv python:3-slim python -m http.server 8081
```

> The mounts above assume each volume's content **starts at the hash/cam dirs** (inventory line "A").
> If `remote_volume_inventory.sh` reports line "B" (a volume already contains a `faces/` subdir),
> mount that volume at `/srv` instead of `/srv/faces` and re-check.

## Forward the port + point the POC at it

From this machine (the one running the POC backend and your browser):

```bash
ssh -L 8081:localhost:8081 <user>@<host>
export IMAGE_BASE_URL="http://localhost:8081/"
# VIDEO_PUBLIC_BASE_URL defaults to IMAGE_BASE_URL; set it only if clips live elsewhere.
python poc/server.py
```

`poc/server.py` is the entrypoint (FastAPI + SSE; serves the built React SPA from `poc/web/dist`).
With the forward up, `faces/<dir>/<id>.jpg` resolves to `http://localhost:8081/faces/<dir>/<id>.jpg`;
bodies likewise; and `analyze_video` downloads `videos/<camId>/<ts>.mp4` from the same base.

## Verify

```bash
curl -I http://localhost:8081/faces/0H8NOSPb1SW069A/dtmzQMdKUr6CY34.jpg   # -> 200 (thumbnail)
curl -I http://localhost:8081/bodies/0H8NOSPb1SW069A/cPR76DIvolWeviM.jpg  # -> 200 (thumbnail)
curl -I http://localhost:8081/videos/1/1779729550.mp4                     # -> 200 (clip download)
```

Then open the POC, ask for face images on a search result, and confirm the thumbnail grid renders.

## Caveat

This serves files over an **unauthenticated** forwarded local port. Fine for a local POC/demo; not a
production exposure.
