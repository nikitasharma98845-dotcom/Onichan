"""Focused validation tests for agent image normalization."""

import base64
import io
import sys
import unittest
from pathlib import Path

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "bot_src"))
from modules.agent_media import (
    MAX_IMAGE_EDGE,
    MAX_IMAGE_PIXELS,
    MAX_NORMALIZED_BYTES,
    MAX_UPLOAD_BYTES,
    ImageValidationError,
    normalize_image,
)


def make_image_bytes(image, image_format="PNG", **save_options):
    output = io.BytesIO()
    image.save(output, format=image_format, **save_options)
    return output.getvalue()


class AgentMediaTests(unittest.TestCase):
    def test_png_and_jpeg_are_normalized_to_sanitized_jpeg(self):
        for image_format in ("PNG", "JPEG"):
            with self.subTest(image_format=image_format):
                source = make_image_bytes(Image.new("RGB", (32, 24), "navy"), image_format)
                normalized = normalize_image(source)
                self.assertEqual(normalized.mime_type, "image/jpeg")
                self.assertEqual((normalized.width, normalized.height), (32, 24))
                self.assertLessEqual(len(normalized.data), MAX_NORMALIZED_BYTES)
                decoded = Image.open(io.BytesIO(normalized.data))
                self.assertEqual(decoded.format, "JPEG")
                self.assertEqual(decoded.getexif(), {})

    def test_webp_is_accepted(self):
        source = make_image_bytes(Image.new("RGB", (12, 10), "orange"), "WEBP")
        normalized = normalize_image(source)
        self.assertEqual(normalized.mime_type, "image/jpeg")
        self.assertEqual((normalized.width, normalized.height), (12, 10))

    def test_orientation_and_metadata_are_removed(self):
        image = Image.new("RGB", (40, 20), "red")
        exif = Image.Exif()
        exif[274] = 6
        source = make_image_bytes(image, "JPEG", exif=exif, comment=b"private metadata")

        normalized = normalize_image(source)
        self.assertEqual((normalized.width, normalized.height), (20, 40))
        decoded = Image.open(io.BytesIO(normalized.data))
        self.assertEqual(decoded.getexif(), {})
        self.assertNotIn("comment", decoded.info)

    def test_output_respects_edge_and_pixel_budget_and_content_block(self):
        source = make_image_bytes(Image.new("RGB", (1600, 1200), "green"))
        normalized = normalize_image(source)
        self.assertLessEqual(max(normalized.width, normalized.height), 1568)
        self.assertLessEqual(normalized.width * normalized.height, 1_600_000)
        self.assertLessEqual(len(normalized.data), MAX_NORMALIZED_BYTES)

        block = normalized.as_content_block()
        self.assertEqual(block["type"], "image_url")
        url = block["image_url"]["url"]
        header, encoded = url.split(",", 1)
        self.assertEqual(header, "data:image/jpeg;base64")
        self.assertEqual(base64.b64decode(encoded), normalized.data)

    def test_rejects_non_bytes_empty_oversized_and_unsupported_formats(self):
        for value in (None, "image", bytearray(b"png")):
            with self.subTest(value=type(value).__name__):
                with self.assertRaises(ImageValidationError):
                    normalize_image(value)
        for value in (b"", b"x" * (MAX_UPLOAD_BYTES + 1), b"not an image"):
            with self.subTest(length=len(value)):
                with self.assertRaises(ImageValidationError):
                    normalize_image(value)

        gif = make_image_bytes(Image.new("RGB", (4, 4)), "GIF")
        with self.assertRaises(ImageValidationError):
            normalize_image(gif)

    def test_rejects_edge_pixel_and_upload_limits(self):
        too_wide = make_image_bytes(Image.new("L", (MAX_IMAGE_EDGE + 1, 1)))
        with self.assertRaises(ImageValidationError):
            normalize_image(too_wide)

        side = int(MAX_IMAGE_PIXELS**0.5) + 1
        too_many_pixels = make_image_bytes(Image.new("L", (side, side)))
        with self.assertRaises(ImageValidationError):
            normalize_image(too_many_pixels)

    def test_rejects_animated_png_and_corrupt_data(self):
        frames = [Image.new("RGB", (8, 8), color) for color in ("red", "blue")]
        animated_png = make_image_bytes(
            frames[0], "PNG", save_all=True, append_images=frames[1:], duration=100, loop=0
        )
        with self.assertRaises(ImageValidationError):
            normalize_image(animated_png)

        corrupt = make_image_bytes(Image.new("RGB", (20, 20)), "PNG")[:-12]
        with self.assertRaises(ImageValidationError):
            normalize_image(corrupt)


if __name__ == "__main__":
    unittest.main()