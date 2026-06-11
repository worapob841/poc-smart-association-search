"""Thai/English color words -> stored color enum (or RGB fallback), and camera alias resolution."""

from __future__ import annotations

COLOR_ENUM = {"BLACK", "BLUE", "GRAY", "GREEN", "ORANGE", "PINK", "RED", "WHITE"}

# Words that map directly to a stored color enum value.
COLOR_WORD_TO_ENUM = {
    "black": "BLACK", "ดำ": "BLACK", "สีดำ": "BLACK",
    "blue": "BLUE", "น้ำเงิน": "BLUE", "สีน้ำเงิน": "BLUE", "ฟ้า": "BLUE", "สีฟ้า": "BLUE",
    "gray": "GRAY", "grey": "GRAY", "เทา": "GRAY", "สีเทา": "GRAY",
    "green": "GREEN", "เขียว": "GREEN", "สีเขียว": "GREEN",
    "orange": "ORANGE", "ส้ม": "ORANGE", "สีส้ม": "ORANGE",
    "pink": "PINK", "ชมพู": "PINK", "สีชมพู": "PINK",
    "red": "RED", "แดง": "RED", "สีแดง": "RED",
    "white": "WHITE", "ขาว": "WHITE", "สีขาว": "WHITE",
}

# Colors with no stored enum value -> reference sRGB for nearest-by-distance fallback.
RGB_FALLBACK = {
    "yellow": (255, 255, 0), "เหลือง": (255, 255, 0), "สีเหลือง": (255, 255, 0),
    "purple": (128, 0, 128), "ม่วง": (128, 0, 128), "สีม่วง": (128, 0, 128),
    "brown": (139, 69, 19), "น้ำตาล": (139, 69, 19), "สีน้ำตาล": (139, 69, 19),
}


def color_to_enum(word):
    """Return ('enum', VALUE) | ('rgb', (r,g,b)) | ('unknown', None) | ('none', None)."""
    if word is None:
        return ("none", None)
    w = str(word).strip()
    if not w:
        return ("none", None)
    if w.upper() in COLOR_ENUM:
        return ("enum", w.upper())
    key = w.lower()
    if key in COLOR_WORD_TO_ENUM:
        return ("enum", COLOR_WORD_TO_ENUM[key])
    if w in COLOR_WORD_TO_ENUM:
        return ("enum", COLOR_WORD_TO_ENUM[w])
    if key in RGB_FALLBACK:
        return ("rgb", RGB_FALLBACK[key])
    if w in RGB_FALLBACK:
        return ("rgb", RGB_FALLBACK[w])
    return ("unknown", None)


# Camera aliases seeded from live data. Location phrases (e.g. "front door"/"ประตูหน้า") are
# intentionally absent -> resolve_camera returns None so the caller can fall back to list_cameras.
CAMERA_ALIASES = {
    "gunnolab-test": 1, "gunnolab": 1, "main": 1, "camera 1": 1, "cam 1": 1,
    "กล้อง 1": 1, "กล้องหลัก": 1,
    "gunnolab-ui-test": 2, "ui": 2, "demo": 2, "camera 2": 2, "cam 2": 2, "กล้อง 2": 2,
}


def resolve_camera(value):
    """Return a camera id (int), or None if the value can't be resolved."""
    if value is None:
        return None
    if isinstance(value, int):
        return value
    v = str(value).strip()
    if v.isdigit():
        return int(v)
    key = v.lower()
    if key in CAMERA_ALIASES:
        return CAMERA_ALIASES[key]
    if v in CAMERA_ALIASES:
        return CAMERA_ALIASES[v]
    return None
