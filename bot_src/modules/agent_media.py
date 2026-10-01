"""Validate and normalize user-supplied image bytes for trusted media handling."""

from __future__ import annotations

import base64
import io
import math
import warnings
from dataclasses import dataclass

from PIL import Image, ImageOps


MAX_UPLOAD_BYTES = 5 * 1024 * 1024
MAX_IMAGE_PIXELS = 20_000_000
MAX_IMAGE_EDGE = 8192
MAX_NORMALIZED_BYTES = 2 * 1024 * 1024

_MAX_NORMALIZED_EDGE = 1568
_MAX_NORMALIZED_PIXELS = 1_600_000
_ALLOWED_FORMATS = {"JPEG", "PNG", "WEBP"}


class ImageValidationError(ValueError):
    """Raised when image bytes are unsupported, unsafe, or cannot be decoded."""


@dataclass(frozen=True)
class NormalizedImage:
    data: bytes
    mime_type: str
    width: int
    height: int

    def as_content_block(self) -> dict[str, object]:
        """Return an OpenAI image_url content block containing a data URL."""
        encoded = base64.b64encode(self.data).decode("ascii")
        return {
            "type": "image_url",
            "image_url": {"url": f"data:{self.mime_type};base64,{encoded}"},
        }


def _check_image_header(image: Image.Image) -> None:
    if image.format not in _ALLOWED_FORMATS:
        raise ImageValidationError("Only JPEG, PNG, and WebP images are accepted.")

    width, height = image.size
    if width <= 0 or height <= 0:
        raise ImageValidationError("Image dimensions must be positive.")
    if width > MAX_IMAGE_EDGE or height > MAX_IMAGE_EDGE:
        raise ImageValidationError("Image edge exceeds the allowed limit.")
    if width * height > MAX_IMAGE_PIXELS:
        raise ImageValidationError("Image pixel count exceeds the allowed limit.")

    if getattr(image, "is_animated", False) or getattr(image, "n_frames", 1) != 1:
        raise ImageValidationError("Animated images are not accepted.")


def _normalized_size(width: int, height: int) -> tuple[int, int]:
    scale = min(
        1.0,
        _MAX_NORMALIZED_EDGE / max(width, height),
        math.sqrt(_MAX_NORMALIZED_PIXELS / (width * height)),
    )
    new_width = max(1, int(width * scale))
    new_height = max(1, int(height * scale))
    # Protect the hard limits against floating-point rounding.
    while max(new_width, new_height) > _MAX_NORMALIZED_EDGE:
        if new_width >= new_height:
            new_width -= 1
        else:
            new_height -= 1
    while new_width * new_height > _MAX_NORMALIZED_PIXELS:
        if new_width / width >= new_height / height:
            new_width -= 1
        else:
            new_height -= 1
    return max(1, new_width), max(1, new_height)


def normalize_image(data: bytes) -> NormalizedImage:
    """Validate image bytes and return metadata-free, bounded JPEG bytes."""
    if not isinstance(data, bytes):
        raise ImageValidationError("Image input must be bytes.")
    if not data:
        raise ImageValidationError("Image input is empty.")
    if len(data) > MAX_UPLOAD_BYTES:
        raise ImageValidationError("Image upload exceeds the allowed byte limit.")

    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            # verify() checks the encoded image structure without decoding pixels.
            with Image.open(io.BytesIO(data)) as probe:
                _check_image_header(probe)
                probe.verify()

            # Pillow requires a fresh image object after verify() before decoding.
            with Image.open(io.BytesIO(data)) as source:
                _check_image_header(source)
                source.load()
                oriented = ImageOps.exif_transpose(source)
                rgb = oriented.convert("RGB")

        width, height = rgb.size
        target_size = _normalized_size(width, height)
        if target_size != rgb.size:
            rgb = rgb.resize(target_size, Image.Resampling.LANCZOS)

        # Copy into a fresh image to ensure source metadata is not propagated.
        clean = Image.new("RGB", rgb.size)
        clean.paste(rgb)

        output = io.BytesIO()
        for quality in (90, 85, 80, 75, 70, 65, 60, 55, 50, 45, 40, 35):
            output.seek(0)
            output.truncate(0)
            clean.save(
                output,
                format="JPEG",
                quality=quality,
                optimize=True,
                progressive=True,
            )
            if output.tell() <= MAX_NORMALIZED_BYTES:
                break

        normalized = output.getvalue()
        if len(normalized) > MAX_NORMALIZED_BYTES:
            raise ImageValidationError("Normalized image exceeds the allowed byte limit.")

        return NormalizedImage(
            data=normalized,
            mime_type="image/jpeg",
            width=clean.width,
            height=clean.height,
        )
    except ImageValidationError:
        raise
    except Exception as exc:
        # This includes Pillow format/decode errors and decompression-bomb failures.
        raise ImageValidationError("Image data is malformed, corrupt, or unsafe.") from exc