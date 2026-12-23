"""Coordinates refer to pixel centres. Hit regions use half-open edges."""
from app.domain.display import DeviceProfile


def reading_point(profile: DeviceProfile, x: int, y: int) -> tuple[int, int]:
    w, h = profile.native_width, profile.native_height
    if not (0 <= x < w and 0 <= y < h):
        raise ValueError("point outside native image")
    return {0: (x, y), 90: (h - 1 - y, x), 180: (w - 1 - x, h - 1 - y),
            270: (y, w - 1 - x)}[profile.mount_clockwise]


def native_point(profile: DeviceProfile, u: int, v: int) -> tuple[int, int]:
    rw, rh = profile.reading_size
    if not (0 <= u < rw and 0 <= v < rh):
        raise ValueError("point outside reading image")
    w, h = profile.native_width, profile.native_height
    return {0: (u, v), 90: (v, h - 1 - u), 180: (w - 1 - u, h - 1 - v),
            270: (w - 1 - v, u)}[profile.mount_clockwise]
