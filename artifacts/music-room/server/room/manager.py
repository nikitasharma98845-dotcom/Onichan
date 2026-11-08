import math
import random
import secrets
import time
from collections import OrderedDict
from dataclasses import dataclass, field, asdict, replace

QUEUE_LIMIT = 50


def now_ms() -> int:
    return int(time.time() * 1000)


@dataclass
class Track:
    id: str            # YouTube video id or a direct-audio source identity
    title: str
    duration_sec: int
    thumbnail: str | None = None
    added_by: str | None = None
    entry_id: str | None = None
    source_url: str | None = None
    source_name: str | None = None
    media_type: str = "video"
    audio_url: str | None = None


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
    playback_id: str = ""
    shuffle: bool = False
    repeat: str = "off"
    unshuffled: list[str] = field(default_factory=list)
    # Successful request receipts survive a socket reconnect, not a room restart.
    receipts: OrderedDict = field(default_factory=OrderedDict, repr=False)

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
            "playback_id": self.playback_id,
            "shuffle": self.shuffle,
            "repeat": self.repeat,
            "has_previous": bool(self.index > 0 or (
                self.repeat == "all" and len(self.queue) > 1)),
            "status": self.status,
            "track": asdict(cur) if cur else None,
            "started_at": self.started_at,
            "position": round(self.position(), 2),
            "server_now": now_ms(),
            "up_next": [asdict(t) for t in self.queue[self.index + 1:]],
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
        if len(room.queue) - room.index >= QUEUE_LIMIT:
            raise ValueError("The queue is full (50 tracks). Wait for a song to finish.")
        # Retain bounded history until its space is needed by a new request.
        # Total retained entries (history + current + pending) never exceeds 50.
        trim = max(0, len(room.queue) - QUEUE_LIMIT + 1)
        if trim:
            room.queue = room.queue[trim:]
            room.index -= trim
        queued = replace(track, entry_id="q" + secrets.token_urlsafe(12))
        room.queue.append(queued)
        room.unshuffled.append(queued.entry_id)
        if room.shuffle and room.status != "idle":
            entry = room.queue.pop()
            room.queue.insert(random.SystemRandom().randint(room.index + 1, len(room.queue)), entry)
        if room.status == "idle":
            room.index = len(room.queue) - 1
            self._start(room, 0, new_playback=True)
        else:
            room.version += 1
        room.unshuffled = [eid for eid in room.unshuffled
                           if any(t.entry_id == eid for t in room.queue)]
        # The input is not made into a shared mutable queue entry.
        return next(i for i, t in enumerate(room.queue) if t is queued) - room.index

    def _start(self, room: Room, pos: float, *, new_playback: bool = False,
               paused: bool = False):
        room.status = "paused" if paused else "playing"
        room.paused_pos = pos
        room.started_at = now_ms() - int(pos * 1000)
        if new_playback:
            room.playback_id = secrets.token_urlsafe(16)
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
            room.playback_id = secrets.token_urlsafe(16)
            room.version += 1
        elif room.status == "playing":
            self._start(room, sec, new_playback=True)

    def skip(self, room: Room, expected_version: int | None = None, *,
             playback_id: str | None = None, natural: bool = False,
             unavailable: bool = False) -> bool:
        if expected_version is not None and expected_version != room.version:
            return False
        if playback_id is not None and playback_id != room.playback_id:
            return False
        if not room.current():
            return False
        paused = room.status == "paused"
        if natural and room.repeat == "one" and not unavailable:
            self._start(room, 0, new_playback=True)
            return True
        if unavailable:
            # A blocked entry must not create an endless repeat-one/all loop.
            room.queue.pop(room.index)
            if room.current():
                self._start(room, 0, new_playback=True, paused=paused)
                return True
        elif room.index + 1 < len(room.queue):
            room.index += 1
            self._start(room, 0, new_playback=True, paused=paused)
            return True
        if room.repeat == "all" and room.queue:
            room.index = 0
            if room.shuffle:
                random.SystemRandom().shuffle(room.queue)
            self._start(room, 0, new_playback=True, paused=paused)
        else:
            room.index = len(room.queue)
            room.status = "idle"
            room.paused_pos = 0
            room.playback_id = secrets.token_urlsafe(16)
            room.version += 1
        return True

    def previous(self, room: Room):
        if room.current() and room.position() > 3:
            self.seek(room, 0)
            return
        paused = room.status == "paused"
        if room.index > 0:
            room.index -= 1
        elif room.repeat == "all" and len(room.queue) > 1:
            room.index = len(room.queue) - 1
        elif not room.current():
            raise ValueError("There is no earlier song in this room.")
        self._start(room, 0, new_playback=True, paused=paused)

    def set_repeat(self, room: Room, mode: str):
        if mode not in ("off", "one", "all"):
            raise ValueError("Choose repeat off, one or all.")
        room.repeat = mode
        room.version += 1

    def set_shuffle(self, room: Room, enabled: bool):
        if type(enabled) is not bool:
            raise ValueError("Choose shuffle on or off.")
        if enabled == room.shuffle:
            return
        pending = room.queue[room.index + 1:]
        if enabled:
            room.unshuffled = [t.entry_id for t in room.queue]
            random.SystemRandom().shuffle(pending)
        else:
            rank = {eid: i for i, eid in enumerate(room.unshuffled)}
            pending.sort(key=lambda t: rank.get(t.entry_id, QUEUE_LIMIT))
        room.queue[room.index + 1:] = pending
        room.shuffle = enabled
        room.version += 1

    def edit_queue(self, room: Room, action: str, entry_id: str | None = None,
                   position: int | None = None):
        if action == "clear":
            del room.queue[room.index + 1:]
            room.version += 1
            return
        idx = next((i for i in range(room.index + 1, len(room.queue))
                    if room.queue[i].entry_id == entry_id), None)
        if idx is None:
            raise ValueError("That queued song has changed. Refresh and try again.")
        if action == "remove":
            room.queue.pop(idx)
        elif action in ("next", "play", "move"):
            target = 0 if action != "move" else position
            if type(target) is not int or not 0 <= target < len(room.queue) - room.index - 1:
                raise ValueError("Choose a valid queue position.")
            item = room.queue.pop(idx)
            room.queue.insert(room.index + 1 + target, item)
            if action == "play":
                self.skip(room)
                self.resume(room)
                return
        else:
            raise ValueError("Unknown queue action.")
        room.version += 1

    def close(self, room: Room):
        if self.rooms.get(room.room_id) is room:
            self.rooms.pop(room.room_id, None)
        if self.by_chat.get(room.chat_id) == room.room_id:
            self.by_chat.pop(room.chat_id, None)


rooms = RoomManager()
