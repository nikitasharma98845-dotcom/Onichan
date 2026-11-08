"""Public, user-supplied audio links only. Never download or extract media."""

import asyncio
import hashlib
import ipaddress
import re
import socket
from urllib.parse import unquote, urlsplit

from .manager import Track

MAX_AUDIO_DURATION = 14400
AUDIO_EXTENSIONS = (".mp3", ".m4a", ".aac", ".ogg", ".opus", ".wav")
EXCLUDED_PROVIDERS = (
    "youtube.com", "youtu.be", "youtube-nocookie.com", "googlevideo.com",
    "spotify.com", "scdn.co",
)
LOCAL_SUFFIXES = (
    ".localhost", ".local", ".internal", ".lan", ".home", ".corp",
    ".test", ".example", ".invalid", ".onion",
)


def audio_url_parts(value: object):
    """Validate syntax before DNS, without making an HTTP request."""
    if not isinstance(value, str) or not 1 <= len(value.strip()) <= 1400:
        raise ValueError("Enter a direct HTTPS audio link (maximum 1400 characters).")
    url = value.strip()
    if any(c.isspace() or ord(c) < 32 or ord(c) == 127 for c in url) or "\\" in url:
        raise ValueError("Use an audio link without spaces or control characters.")
    try:
        parts = urlsplit(url)
        host = (parts.hostname or "").lower().rstrip(".")
        port = parts.port
    except ValueError:
        raise ValueError("Enter a valid direct HTTPS audio link.") from None
    if (parts.scheme != "https" or not host or port not in (None, 443)
            or parts.username is not None or parts.password is not None or parts.fragment):
        raise ValueError("Use a public HTTPS audio link without credentials, fragments or custom ports.")
    if any(host == provider or host.endswith("." + provider) for provider in EXCLUDED_PROVIDERS):
        raise ValueError("YouTube and Spotify links cannot be converted to audio-only playback. Choose Video for YouTube.")
    if not unquote(parts.path).lower().endswith(AUDIO_EXTENSIONS):
        raise ValueError("Use a direct MP3, M4A, AAC, OGG, OPUS or WAV file link, not a webpage or video.")
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        if (not re.fullmatch(r"[a-z0-9](?:[a-z0-9.-]*[a-z0-9])?", host)
                or "." not in host or ".." in host or host.endswith(LOCAL_SUFFIXES)):
            raise ValueError("Use a public audio host, not a local or internal address.") from None
    else:
        if not address.is_global:
            raise ValueError("Local, private and reserved audio addresses are not supported.")
    return url, host


async def public_addresses(host: str) -> list[str]:
    """DNS only. The server never fetches or proxies user media URLs."""
    try:
        result = await asyncio.wait_for(
            asyncio.get_running_loop().getaddrinfo(host, 443, type=socket.SOCK_STREAM),
            timeout=3,
        )
    except (TimeoutError, OSError, UnicodeError):
        raise ValueError("The audio host could not be resolved. Check the link and try again.") from None
    return [item[4][0] for item in result]


async def validate_audio_url(value: object) -> str:
    url, host = audio_url_parts(value)
    addresses = await public_addresses(host)
    try:
        public = bool(addresses) and all(ipaddress.ip_address(a).is_global for a in addresses)
    except ValueError:
        public = False
    if not public:
        raise ValueError("The audio host must resolve only to public internet addresses.")
    return url


async def audio_track(msg: dict, added_by: str) -> Track:
    if msg.get("can_share") is not True:
        raise ValueError("Confirm that you can share this audio with the room.")
    title, duration = msg.get("title"), msg.get("duration_sec")
    if not isinstance(title, str) or not 1 <= len(title.strip()) <= 200:
        raise ValueError("Enter an audio title (maximum 200 characters).")
    # Metadata is measured by the submitting browser, not extracted by this
    # service. Bound it exactly like YouTube tracks; live/infinite streams do
    # not participate in the seekable synchronized queue.
    if type(duration) is not int or not 1 <= duration <= MAX_AUDIO_DURATION:
        raise ValueError("Choose a finite audio file between 1 second and 4 hours.")
    url = await validate_audio_url(msg.get("url"))
    return Track(
        id="audio_" + hashlib.sha256(url.encode()).hexdigest()[:32],
        title=" ".join(title.split()),
        duration_sec=duration,
        added_by=added_by,
        source_name="Direct audio",
        media_type="audio",
        audio_url=url,
    )
