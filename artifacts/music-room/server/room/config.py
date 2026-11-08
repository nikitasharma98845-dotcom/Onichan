"""Music Room shares Onichan's bot identity, but never starts another poller."""

import os
import re
from ipaddress import ip_address
from dataclasses import dataclass, field
from urllib.parse import urlencode, urlsplit


def default_public_url() -> str:
    # A workspace preview can require Replit sign-in before our app even loads.
    # Never advertise it to Telegram users as their player URL.
    return os.getenv("MUSIC_ROOM_PUBLIC_URL", "").strip()


@dataclass
class Settings:
    token: str = field(default_factory=lambda: os.getenv("BOT_TOKEN", "").strip(),
                       repr=False)
    bot_username: str = ""
    main_app_ready: bool = False
    premium_emojis: bool = True
    public_url: str = field(default_factory=default_public_url)
    spotify_client_id: str = field(default_factory=lambda: os.getenv("SPOTIFY_CLIENT_ID", "").strip())
    spotify_quota_mode: str = field(default_factory=lambda:
                                   os.getenv("SPOTIFY_QUOTA_MODE", "unverified").strip())
    prefix: str = field(default_factory=lambda:
                        "/" + os.getenv("BASE_PATH", "/music-room/").strip("/"))

    def __post_init__(self):
        if self.bot_username and not re.fullmatch(r"[A-Za-z0-9_]{5,32}", self.bot_username):
            self.bot_username = ""
        self.prefix = self.prefix.rstrip("/")

    @property
    def websocket_path(self) -> str:
        return self.prefix + "/ws"

    def room_link(self, room_id: str, *, private: bool = False) -> str:
        self.validate_room_id(room_id)
        if not self.bot_username:
            return ""
        if self.main_app_ready and not private:
            if len(room_id) > 58:
                raise ValueError("Room reference is too long for a Telegram Mini App link.")
            return f"https://t.me/{self.bot_username}?" + urlencode(
                {"startapp": f"music_{room_id}", "mode": "fullscreen"})
        return f"https://t.me/{self.bot_username}?" + urlencode({"start": f"mr_{room_id}"})

    def public_player_url(self) -> str:
        parsed = urlsplit(self.public_url)
        # Accessing .port also rejects malformed or out-of-range ports.
        parsed.port
        host = (parsed.hostname or "").lower().rstrip(".")
        if (parsed.scheme != "https" or not host or parsed.username
                or parsed.password or parsed.query or parsed.fragment
                or any(char.isspace() for char in self.public_url)):
            raise ValueError("Set MUSIC_ROOM_PUBLIC_URL to the published HTTPS player address.")
        if (host in ("localhost", "replit.com") or host.endswith(
                (".replit.dev", ".repl.co", ".localhost", ".local", ".replit.com"))):
            raise ValueError("Use the public published app address, not a private development preview.")
        try:
            address = ip_address(host)
        except ValueError:
            address = None
        if address and not address.is_global:
            raise ValueError("The player needs a publicly reachable HTTPS address.")
        return self.public_url.rstrip("/")

    @staticmethod
    def validate_room_id(room_id: str):
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", room_id):
            raise ValueError("Invalid room reference.")

    def launch_url(self, room_id: str) -> str:
        self.validate_room_id(room_id)
        return self.public_player_url() + "?" + urlencode({"room": room_id})

    def spotify_callback_url(self) -> str:
        parsed = urlsplit(self.public_player_url())
        return f"{parsed.scheme}://{parsed.netloc}/api/music-room/spotify/callback"

    def spotify_setup_error(self) -> str | None:
        if not re.fullmatch(r"[a-fA-F0-9]{32}", self.spotify_client_id):
            return "The owner must configure SPOTIFY_CLIENT_ID from a Spotify developer app."
        try:
            self.spotify_callback_url()
        except ValueError:
            return "The owner must configure the public published Music Room URL first."
        return None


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
