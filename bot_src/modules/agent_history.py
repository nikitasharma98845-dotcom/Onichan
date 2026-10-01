"""Bounded, RAM-only conversation content for the review-only assistant."""

from __future__ import annotations

from copy import deepcopy
from typing import Any

MAX_HISTORY_MESSAGES = 20
MAX_HISTORY_TEXT_CHARS = 60_000
MAX_HISTORY_IMAGES = 2
MAX_HISTORY_IMAGE_CHARS = 6 * 1024 * 1024


def _content_size(content: Any) -> tuple[int, int, int]:
    if isinstance(content, str):
        return len(content), 0, 0
    if not isinstance(content, list) or not content:
        raise ValueError("Invalid assistant conversation content")
    text_chars = images = image_chars = 0
    for block in content:
        if not isinstance(block, dict):
            raise ValueError("Invalid assistant conversation block")
        if block.get("type") == "text" and isinstance(block.get("text"), str):
            text_chars += len(block["text"])
        elif block.get("type") == "image_url":
            image = block.get("image_url")
            url = image.get("url") if isinstance(image, dict) else None
            if not isinstance(url, str) or not url.startswith("data:image/jpeg;base64,"):
                raise ValueError("Only normalized inline images may enter history")
            images += 1
            image_chars += len(url)
        else:
            raise ValueError("Unsupported assistant conversation block")
    return text_chars, images, image_chars


def trim_history(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Drop oldest complete turns to bound text and inline image memory."""
    if not isinstance(messages, list):
        raise ValueError("Invalid assistant conversation history")
    result: list[dict[str, Any]] = []
    sizes: list[tuple[int, int, int]] = []
    for item in messages:
        if not isinstance(item, dict) or item.get("role") not in {"user", "assistant"}:
            raise ValueError("Invalid assistant conversation role")
        content = item.get("content")
        size = _content_size(content)
        if item["role"] == "assistant" and not isinstance(content, str):
            raise ValueError("Assistant history must contain text only")
        result.append({"role": item["role"], "content": deepcopy(content)})
        sizes.append(size)

    def over_limit() -> bool:
        return (
            len(result) > MAX_HISTORY_MESSAGES
            or sum(size[0] for size in sizes) > MAX_HISTORY_TEXT_CHARS
            or sum(size[1] for size in sizes) > MAX_HISTORY_IMAGES
            or sum(size[2] for size in sizes) > MAX_HISTORY_IMAGE_CHARS
        )

    while result and (result[0]["role"] == "assistant" or over_limit()):
        first_role = result[0]["role"]
        result.pop(0)
        sizes.pop(0)
        if first_role == "user" and result and result[0]["role"] == "assistant":
            result.pop(0)
            sizes.pop(0)
    return result