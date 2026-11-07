"""Metadata-only YouTube search. No audio downloads, arbitrary URLs or cookies."""

import asyncio
import re
import time
from collections import OrderedDict
from dataclasses import replace
from urllib.parse import parse_qs, urlsplit

import yt_dlp

from .manager import Track

VIDEO_ID = re.compile(r"[A-Za-z0-9_-]{11}")
_slots = asyncio.Semaphore(2)
_cache: OrderedDict[str, tuple[float, Track]] = OrderedDict()


class SearchError(Exception):
    pass


class _QuietLogger:
    def debug(self, _message):
        pass

    def warning(self, _message):
        pass

    def error(self, _message):
        pass


def search_target(query: str, count: int) -> str:
    query = query.strip()
    if not query or len(query) > 200:
        raise ValueError("Enter a song name or a YouTube video link (maximum 200 characters).")
    if VIDEO_ID.fullmatch(query):
        return f"https://www.youtube.com/watch?v={query}"
    if query.startswith(("www.youtube.com/", "youtube.com/", "youtu.be/")):
        query = "https://" + query
    parsed = urlsplit(query)
    if parsed.scheme or parsed.netloc:
        if (parsed.scheme not in ("http", "https") or parsed.username or parsed.password
                or parsed.hostname not in
                {"youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com",
                 "youtu.be"}):
            raise ValueError("Only YouTube video links are supported.")
        try:
            if parsed.port not in (None, 80, 443):
                raise ValueError("Only standard YouTube links are supported.")
        except ValueError:
            raise ValueError("Invalid YouTube link.") from None
        parts = parsed.path.strip("/").split("/")
        video_id = (parts[0] if parsed.hostname == "youtu.be"
                    else parse_qs(parsed.query).get("v", [""])[0]
                    if parsed.path == "/watch"
                    else parts[1] if len(parts) == 2 and parts[0] in ("shorts", "embed")
                    else "")
        if not VIDEO_ID.fullmatch(video_id):
            raise ValueError("Use a single YouTube video link, not a channel or playlist.")
        return f"https://www.youtube.com/watch?v={video_id}"
    if "://" in query or query.startswith("//"):
        raise ValueError("Only YouTube video links are supported.")
    return f"ytsearch{count}:{query}"


def _extract(target: str, count: int, added_by: str | None) -> list[Track]:
    options = {
        "quiet": True, "no_warnings": True, "skip_download": True,
        "extract_flat": "in_playlist", "noplaylist": True,
        "socket_timeout": 12, "retries": 1, "extractor_retries": 1,
        "cachedir": False, "logger": _QuietLogger(),
    }
    with yt_dlp.YoutubeDL(options) as ydl:
        data = ydl.extract_info(target, download=False)
    if not data:
        raise SearchError("YouTube could not return metadata for this request.")
    entries = data.get("entries") if "entries" in data else [data]
    result, seen = [], set()
    for entry in entries or []:
        if not entry:
            continue
        video_id = str(entry.get("id", ""))
        duration = entry.get("duration")
        if (not VIDEO_ID.fullmatch(video_id) or video_id in seen
                or not isinstance(duration, (int, float)) or not 0 < duration <= 14400
                or entry.get("is_live")
                or entry.get("live_status") in ("is_live", "is_upcoming", "post_live")):
            continue
        seen.add(video_id)
        result.append(Track(
            id=video_id, title=str(entry.get("title") or "YouTube track")[:300],
            duration_sec=int(duration),
            thumbnail=f"https://i.ytimg.com/vi/{video_id}/hqdefault.jpg",
            added_by=added_by,
        ))
        if len(result) >= count:
            break
    return result


async def search_tracks(query: str, added_by: str | None = None, count: int = 5) -> list[Track]:
    count = max(1, min(count, 5))
    # Fetch several candidates even for /rsong so a live stream or long mix in
    # first place does not hide the next playable song.
    target = search_target(query, 5)
    video_id = parse_qs(urlsplit(target).query).get("v", [""])[0]
    cached = _cache.get(video_id)
    if cached and time.monotonic() - cached[0] < 900:
        _cache.move_to_end(video_id)
        return [replace(cached[1], added_by=added_by)]
    try:
        await asyncio.wait_for(_slots.acquire(), timeout=2)
    except TimeoutError:
        raise SearchError("Music search is busy. Try again in a moment.") from None
    task = asyncio.create_task(asyncio.to_thread(_extract, target, count, added_by))

    def finished(done: asyncio.Task):
        _slots.release()
        if not done.cancelled():
            done.exception()  # Consume errors even if the HTTP request already timed out.

    task.add_done_callback(finished)
    try:
        # A timed-out request retains its worker slot until extraction actually ends.
        tracks = await asyncio.wait_for(asyncio.shield(task), timeout=25)
        for track in tracks:
            # Only server-fetched metadata is cached; never cache a listener's name.
            _cache[track.id] = (time.monotonic(), replace(track, added_by=None))
            _cache.move_to_end(track.id)
        while len(_cache) > 512:
            _cache.popitem(last=False)
        return tracks
    except TimeoutError:
        raise SearchError("YouTube search timed out. Please try another song.") from None
    except Exception:
        raise SearchError("YouTube search is unavailable. Please try again later.") from None


async def search_track(query: str, added_by: str | None = None) -> Track | None:
    tracks = await search_tracks(query, added_by, count=1)
    return tracks[0] if tracks else None
