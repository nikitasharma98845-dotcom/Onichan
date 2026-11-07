"""Isolated configuration: the existing Onichan token is never a fallback."""

import hmac
import os
import re
from dataclasses import dataclass, field


@dataclass
class Settings:
    token: str = field(default_factory=lambda: os.getenv("MUSIC_ROOM_BOT_TOKEN", "").strip(),
                       repr=False)
    bot_username: str = field(default_factory=lambda: os.getenv("MUSIC_ROOM_BOT_USERNAME", "")
                              .strip().lstrip("@"))
    app_short_name: str = field(default_factory=lambda:
                                os.getenv("MUSIC_ROOM_APP_SHORT_NAME", "room").strip())
    prefix: str = field(default_factory=lambda:
                        "/" + os.getenv("BASE_PATH", "/music-room/").strip("/"))

    def __post_init__(self):
        if not re.fullmatch(r"[A-Za-z0-9_]{3,64}", self.app_short_name):
            self.app_short_name = "room"
        if self.bot_username and not re.fullmatch(r"[A-Za-z0-9_]{5,32}", self.bot_username):
            self.bot_username = ""
        self.prefix = self.prefix.rstrip("/")

    @property
    def conflicts_with_onichan(self) -> bool:
        other = os.getenv("BOT_TOKEN", "")
        return bool(self.token and other and hmac.compare_digest(self.token, other))

    @property
    def websocket_path(self) -> str:
        return self.prefix + "/ws"

    def room_link(self, room_id: str) -> str:
        if not self.bot_username:
            return ""
        return f"https://t.me/{self.bot_username}/{self.app_short_name}?startapp={room_id}"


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
