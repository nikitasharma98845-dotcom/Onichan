import hashlib
import hmac
import json
import os
import time
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from urllib.parse import urlencode

os.environ["MUSIC_ROOM_DISABLE_POLLING"] = "1"
os.environ["MUSIC_ROOM_BOT_TOKEN"] = TOKEN = "123456:ABCdefTest"

from fastapi.testclient import TestClient
from room import web, youtube
from room.config import settings
from room.manager import Track, rooms
from room.rate_limit import limits


def signed(uid=7, room_id="", **fields):
    payload = {
        "user": json.dumps({"id": uid, "first_name": "Test Listener", "username": "listener"}),
        "auth_date": str(int(time.time())), "start_param": room_id,
        **fields,
    }
    text = "\n".join(f"{key}={value}" for key, value in sorted(payload.items()))
    key = hmac.new(b"WebAppData", TOKEN.encode(), hashlib.sha256).digest()
    return urlencode({**payload, "hash": hmac.new(key, text.encode(), hashlib.sha256).hexdigest()})


def track(video_id="aaaaaaaaaaa", title="Test song"):
    return Track(video_id, title, 200, f"https://i.ytimg.com/vi/{video_id}/hqdefault.jpg")


def update(command="/rsong", uid=7, chat_type="supergroup"):
    message = SimpleNamespace(text=command, reply_text=AsyncMock())
    return SimpleNamespace(
        effective_message=message,
        effective_user=SimpleNamespace(id=uid, first_name="Test Host", is_bot=False),
        effective_chat=SimpleNamespace(id=-100, title="Test Group", type=chat_type),
    )


class RoomCase(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        rooms.rooms.clear()
        rooms.by_chat.clear()
        web.sockets.clear()
        limits.events.clear()
        youtube._cache.clear()
        self.patchers = [
            patch.object(settings, "token", TOKEN),
            patch.object(settings, "bot_username", "music_room_test_bot"),
            patch.object(web, "is_member", AsyncMock(return_value=True)),
            patch.object(web, "is_admin", AsyncMock(return_value=False)),
        ]
        for patcher in self.patchers:
            patcher.start()
        self.client = TestClient(web.app)

    def tearDown(self):
        self.client.close()
        for patcher in reversed(self.patchers):
            patcher.stop()
        rooms.rooms.clear()
        rooms.by_chat.clear()
        web.sockets.clear()
        limits.events.clear()
        youtube._cache.clear()

    def room(self, with_track=True):
        room = rooms.get_or_create(-100, 7, "Test Group")
        room.share_url = settings.room_link(room.room_id)
        if with_track:
            rooms.add(room, track())
        return room

    def join(self, connection, room, uid=7):
        connection.send_json({"type": "join", "initData": signed(uid, room.room_id)})
        state = connection.receive_json()
        assert state["type"] == "state", state
        assert connection.receive_json()["type"] == "listeners"
        return state
