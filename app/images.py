"""Checks an upload and turns it into two small JPEGs without any metadata (no GPS position)."""

from __future__ import annotations

import io

from PIL import Image, ImageOps, UnidentifiedImageError

FULL_SIZE = 1280
THUMB_SIZE = 360
# A phone picture has 12 to 50 megapixels; more than this is a decompression bomb.
Image.MAX_IMAGE_PIXELS = 60_000_000


class ImageError(ValueError):
    pass


def _jpeg(img: Image.Image, size: int, quality: int) -> bytes:
    copy = img.copy()
    copy.thumbnail((size, size), Image.Resampling.LANCZOS)
    out = io.BytesIO()
    copy.save(out, format="JPEG", quality=quality, optimize=True, progressive=True)
    return out.getvalue()


def prepare(data: bytes) -> tuple[bytes, bytes]:
    """(full, thumb)"""
    try:
        with Image.open(io.BytesIO(data), formats=("JPEG", "PNG", "WEBP")) as raw:
            if raw.width * raw.height > Image.MAX_IMAGE_PIXELS:
                raise ImageError("Das Bild ist zu groß.")
            img = ImageOps.exif_transpose(raw).convert("RGB")
    except (UnidentifiedImageError, OSError, SyntaxError, Image.DecompressionBombError) as exc:
        raise ImageError("Das Bild lässt sich nicht lesen (erlaubt: JPEG, PNG, WebP).") from exc
    square = ImageOps.fit(img, (min(img.size), min(img.size)))
    return _jpeg(img, FULL_SIZE, 84), _jpeg(square, THUMB_SIZE, 78)
