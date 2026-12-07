"""Snapshots are downscaled to SNAPSHOT_MAX_PX on save, never lost on error."""

import io

from PIL import Image

from workers.critical.snapshot_worker import SNAPSHOT_MAX_PX, _downscale


def _jpeg(w: int, h: int) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (w, h), (200, 30, 30)).save(out, "JPEG", quality=95)
    return out.getvalue()


def test_large_frame_downscaled_keeping_aspect():
    small = _downscale(_jpeg(2560, 1440))
    with Image.open(io.BytesIO(small)) as img:
        assert img.format == "JPEG"
        assert img.size == (SNAPSHOT_MAX_PX, 720)


def test_small_frame_untouched():
    data = _jpeg(640, 480)
    assert _downscale(data) is data


def test_garbage_saved_as_is():
    assert _downscale(b"not an image") == b"not an image"
