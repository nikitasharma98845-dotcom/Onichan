"""Music Room shares Onichan's bot identity, but never starts another poller."""

import os
import re
from dataclasses import dataclass, field
from urllib.parse import urlencode, urlsplit


def default_public_url() -> str:
    explicit = os.getenv("MUSIC_ROOM_PUBLIC_URL", "").strip()
    if explicit:
        return explicit
    domain = os.getenv("REPLIT_DEV_DOMAIN", "").strip()
    prefix = "/" + os.getenv("BASE_PATH", "/music-room/").strip("/")
    return f"https://{domain}{prefix}/room" if domain else ""


@dataclass
class Settings:
    token: str = field(default_factory=lambda: os.getenv("BOT_TOKEN", "").strip(),
                       repr=False)
    bot_username: str = ""
    public_url: str = field(default_factory=default_public_url)
    prefix: str = field(default_factory=lambda:
                        "/" + os.getenv("BASE_PATH", "/music-room/").strip("/"))

    def __post_init__(self):
        if self.bot_username and not re.fullmatch(r"[A-Za-z0-9_]{5,32}", self.bot_username):
            self.bot_username = ""
        self.prefix = self.prefix.rstrip("/")

    @property
    def websocket_path(self) -> str:
        return self.prefix + "/ws"

    def room_link(self, room_id: str) -> str:
        if not self.bot_username:
            return ""
        return f"https://t.me/{self.bot_username}?start=mr_{room_id}"

    def launch_url(self, room_id: str) -> str:
        parsed = urlsplit(self.public_url)
        if (parsed.scheme != "https" or not parsed.hostname or parsed.username
                or parsed.password or parsed.query or parsed.fragment):
            raise ValueError("The Music Room HTTPS launch URL is not configured.")
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", room_id):
            raise ValueError("Invalid room reference.")
        return self.public_url.rstrip("/") + "?" + urlencode({"room": room_id})


settings = Settings()

COMMANDS = [
    {"command": "rsong", "description": "Create or join the group room; optionally add a song"},
    {"command": "rplay", "description": "Search and add a song to the shared queue"},
    {"command": "rpause", "description": "Pause for everyone (host or group admin)"},
    {"command": "rresume", "description": "Resume for everyone (host or group admin)"},
    {"command": "rskip", "description": "Skip the current song (host or group admin)"},
    {"command": "rlisteners", "description": "Show the people listening in this room"},
    {"command": "rend", "description": "End the room (host or group admin)"},
]
