import math
import secrets
import time
from dataclasses import dataclass, field, asdict


def now_ms() -> int:
    return int(time.time() * 1000)


@dataclass
class Track:
    id: str            # YouTube video id
    title: str
    duration_sec: int
    thumbnail: str | None = None
    added_by: str | None = None


@dataclass
class Room:
    room_id: str
    chat_id: int
    host_id: int
    queue: list[Track] = field(default_factory=list)
    index: int = 0                 # queue mein current gaana
    status: str = "idle"           # idle | playing | paused
    started_at: int = 0            # server ms jab current gaane ka 0:00 tha
    paused_pos: float = 0.0        # pause ke waqt position (sec)
    version: int = 0               # har change pe +1 (duplicate "ended" rokne ke liye)
    listeners: dict[int, dict] = field(default_factory=dict)
    empty_since: int | None = None   # kab se koi listener nahi
    chat_title: str = "Group Music Room"
    share_url: str = ""

    def current(self) -> Track | None:
        return self.queue[self.index] if 0 <= self.index < len(self.queue) else None

    def position(self) -> float:
        if self.status == "playing":
            return max(0.0, (now_ms() - self.started_at) / 1000)
        return self.paused_pos

    def snapshot(self) -> dict:
        cur = self.current()
        return {
            "type": "state",
            "room_id": self.room_id,
            "chat_title": self.chat_title,
            "host_id": self.host_id,
            "share_url": self.share_url,
            "version": self.version,
            "status": self.status,
            "track": asdict(cur) if cur else None,
            "started_at": self.started_at,
            "position": round(self.position(), 2),
            "server_now": now_ms(),
            "up_next": [asdict(t) for t in self.queue[self.index + 1:self.index + 11]],
            "queue_count": max(0, len(self.queue) - self.index - 1),
        }


class RoomManager:
    def __init__(self):
        self.rooms: dict[str, Room] = {}
        self.by_chat: dict[int, str] = {}

    def get_or_create(self, chat_id: int, host_id: int, chat_title: str = "") -> Room:
        if chat_id in self.by_chat:
            room = self.rooms[self.by_chat[chat_id]]
            if chat_title:
                room.chat_title = chat_title[:150]
            return room
        if len(self.rooms) >= 200:
            raise ValueError("All rooms are busy. Try again when another room ends.")
        room_id = "r" + secrets.token_urlsafe(16)
        room = Room(room_id=room_id, chat_id=chat_id, host_id=host_id,
                    chat_title=chat_title[:150] or "Group Music Room")
        self.rooms[room_id] = room
        self.by_chat[chat_id] = room_id
        return room

    def add(self, room: Room, track: Track) -> int:
        if self.rooms.get(room.room_id) is not room:
            raise ValueError("This room has ended. Create another with /rsong.")
        if len(room.queue) - room.index >= 50:
            raise ValueError("The queue is full (50 tracks). Wait for a song to finish.")
        # Played history is not needed in the in-memory room.
        if room.index:
            room.queue = room.queue[room.index:]
            room.index = 0
        room.queue.append(track)
        if room.status == "idle":
            room.index = len(room.queue) - 1
            self._start(room, 0)
        else:
            room.version += 1
        return len(room.queue) - room.index - 1   # queue mein position (0 = abhi chal raha)

    def _start(self, room: Room, pos: float):
        room.status = "playing"
        room.started_at = now_ms() - int(pos * 1000)
        room.version += 1

    def pause(self, room: Room):
        if room.status == "playing":
            room.paused_pos = room.position()
            room.status = "paused"
            room.version += 1

    def resume(self, room: Room):
        if room.status == "paused":
            self._start(room, room.paused_pos)

    def seek(self, room: Room, sec: float):
        cur = room.current()
        if not cur or not math.isfinite(sec):
            raise ValueError("Choose a valid playback position.")
        sec = min(max(0.0, sec), float(cur.duration_sec))
        if room.status == "paused":
            room.paused_pos = sec
            room.version += 1
        elif room.status == "playing":
            self._start(room, sec)

    def skip(self, room: Room, expected_version: int | None = None) -> bool:
        """expected_version diya ho aur match na kare to kuch mat karo (duplicate 'ended')."""
        if expected_version is not None and expected_version != room.version:
            return False
        if not room.current():
            return False
        if room.index + 1 < len(room.queue):
            room.index += 1
            self._start(room, 0)
        else:
            room.index = len(room.queue)
            room.status = "idle"
            room.paused_pos = 0
            room.version += 1
        return True

    def close(self, room: Room):
        self.rooms.pop(room.room_id, None)
        self.by_chat.pop(room.chat_id, None)


rooms = RoomManager()
