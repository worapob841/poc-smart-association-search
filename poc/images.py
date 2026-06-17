"""Map DB image paths (e.g. 'faces/<dir>/<id>.jpg') to URLs on a port-forwarded static server.

The face/body crops live in a Docker volume on another machine. Serve that volume root with a
static file server there and SSH-forward it here, then set IMAGE_BASE_URL to the forwarded address.
If IMAGE_BASE_URL is unset, thumbnails are disabled and the app still works.
"""

from __future__ import annotations

import os


def base_url() -> str:
    return os.environ.get("IMAGE_BASE_URL", "").strip()


def enabled() -> bool:
    return bool(base_url())


def to_url(path: str | None) -> str | None:
    """Stored paths are relative to the volume root (the dir that holds faces/ and bodies/)."""
    if not path:
        return None
    base = base_url()
    if not base:
        return None
    return base.rstrip("/") + "/" + str(path).lstrip("/")
