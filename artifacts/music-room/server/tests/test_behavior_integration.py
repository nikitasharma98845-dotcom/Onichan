import json
import secrets
import time
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import httpx
from telegram import Update

from helpers import RoomCase, TOKEN, main_bridge, track
from room import commands
from room.bot import runtime
from room.manager import rooms


def telegram_update(text="/rsong test", uid=7, private=False, update_id=123):
    command = text.split()[0]
    return {
        "update_id": update_id,
        "message": {
            "message_id": update_id, "date": int(time.time()), "text": text,
            "entities": [{"type": "bot_command", "offset": 0, "length": len(command)}],
            "from": {"id": uid, "is_bot": False, "first_name": "Test Listener"},
            "chat": {"id": uid if private else -100,
                     "type": "private" if private else "supergroup", "title": "Test Group"},
        },
    }


class ExistingBotIntegration(RoomCase):
    def setUp(self):
        super().setUp()
        self.bot = SimpleNamespace(
            id=123456, username="music_room_test_bot", token=TOKEN, send_message=AsyncMock())
        for patcher in [patch.object(runtime, "bot", self.bot),
                        patch.object(runtime, "status", "online")]:
            patcher.start()
            self.patchers.append(patcher)

    def signed_request(self, payload, *, nonce=None, timestamp=None, token=TOKEN):
        body = json.dumps(payload, separators=(",", ":")).encode()
        timestamp = timestamp or str(int(time.time()))
        nonce = nonce or secrets.token_hex(16)
        headers = {
            "Content-Type": "application/json", "X-Music-Timestamp": timestamp,
            "X-Music-Nonce": nonce,
            "X-Music-Signature": main_bridge.sign_request(token, body, timestamp, nonce),
        }
        return body, headers

    def post_command(self, payload, **options):
        body, headers = self.signed_request(payload, **options)
        return self.client.post("/api/music-room/internal/command", content=body, headers=headers)

    async def test_existing_poller_handoff_creates_room_and_sends_main_bot_link(self):
        async def post(url, *, content, headers):
            result = self.client.post("/api/music-room/internal/command", content=content, headers=headers)
            return httpx.Response(result.status_code, json=result.json(), request=httpx.Request("POST", url))

        client = SimpleNamespace(post=AsyncMock(side_effect=post))
        # Special methods need to be on a class rather than a SimpleNamespace instance.
        class Client:
            async def __aenter__(self):
                return client

            async def __aexit__(self, *args):
                return False

        incoming = Update.de_json(telegram_update(), self.bot)
        with patch.object(main_bridge.httpx, "AsyncClient", return_value=Client()):
            with patch.object(commands, "search_track", AsyncMock(return_value=track())):
                await main_bridge.forward_music_command(incoming, SimpleNamespace(bot=self.bot))
        self.assertEqual(len(rooms.rooms), 1)
        room = rooms.rooms[rooms.by_chat[-100]]
        self.assertEqual(room.status, "playing")
        reply = self.bot.send_message.call_args.kwargs
        self.assertEqual(reply["chat_id"], -100)
        button = reply["reply_markup"].inline_keyboard[0][0]
        self.assertEqual(button.url, f"https://t.me/music_room_test_bot?startapp=music_{room.room_id}&mode=fullscreen")
        self.assertNotIn("/room?startapp=", button.url)

    async def test_private_start_sends_real_web_app_button_and_preserves_default_start(self):
        room = self.room()
        result = self.post_command(telegram_update(f"/start mr_{room.room_id}", private=True))
        self.assertEqual(result.status_code, 200, result.text)
        reply = self.bot.send_message.call_args.kwargs
        self.assertEqual(reply["chat_id"], 7)
        button = reply["reply_markup"].inline_keyboard[0][0]
        self.assertEqual(button.text, "Open Music Room")
        self.assertEqual(button.web_app.url, f"https://music.example/music-room/room?room={room.room_id}")
        self.assertIsNone(button.url)
        self.assertFalse(main_bridge.ROOM_START.fullmatch("/start referral_123"))
        self.assertFalse(main_bridge.ROOM_START.fullmatch("/start"))
        self.assertTrue(main_bridge.ROOM_START.fullmatch(f"/start mr_{room.room_id}"))

    async def test_all_control_commands_mutate_the_same_room(self):
        room = self.room()
        rooms.add(room, track("bbbbbbbbbbb"))
        for command, status in (("/rpause", "paused"), ("/rresume", "playing"), ("/rskip", "playing")):
            response = self.post_command(telegram_update(command))
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(room.status, status)
        self.assertEqual(room.current().id, "bbbbbbbbbbb")
        self.assertEqual(self.post_command(telegram_update("/rlisteners")).status_code, 200)
        self.assertEqual(self.post_command(telegram_update("/rend")).status_code, 200)
        self.assertNotIn(room.room_id, rooms.rooms)

    async def test_bridge_rejects_missing_wrong_stale_replayed_and_tampered_signatures(self):
        payload = telegram_update()
        self.assertEqual(self.client.post("/api/music-room/internal/command", json=payload).status_code, 401)
        self.assertEqual(self.post_command(payload, token="wrong-test-token").status_code, 401)
        self.assertEqual(self.post_command(payload, timestamp=str(int(time.time()) - 120)).status_code, 401)
        body, headers = self.signed_request(payload)
        with patch.object(commands, "dispatch_update", AsyncMock()) as dispatch:
            first = self.client.post("/api/music-room/internal/command", content=body, headers=headers)
            self.assertEqual(first.status_code, 200)
            second = self.client.post("/api/music-room/internal/command", content=body, headers=headers)
            self.assertEqual(second.status_code, 401)
            dispatch.assert_awaited_once()
        body, headers = self.signed_request(payload)
        tampered = body.replace(b"/rsong", b"/rend")
        self.assertEqual(self.client.post(
            "/api/music-room/internal/command", content=tampered, headers=headers).status_code, 401)

    async def test_bridge_only_accepts_music_commands_and_bounds_body_size(self):
        for text in ("/wallet", "/start referral_123", "/start mr_../../bad"):
            self.assertEqual(self.post_command(telegram_update(text)).status_code, 400)
        self.assertEqual(self.client.post(
            "/api/music-room/internal/command", content=b"x" * 33000).status_code, 413)

    async def test_room_launch_denies_nonmembers(self):
        from room import web
        room = self.room()
        web.is_member.return_value = False
        result = self.post_command(telegram_update(f"/start mr_{room.room_id}", uid=9, private=True))
        self.assertEqual(result.status_code, 200)
        reply = self.bot.send_message.call_args.kwargs
        self.assertIn("Join the Telegram group", reply["text"])
        self.assertIsNone(reply.get("reply_markup"))

    async def test_signed_health_checks_same_bot_identity_without_messages(self):
        for bot_id, status in ((123456, 200), (999999, 403)):
            body, headers = self.signed_request({"bot_id": bot_id})
            result = self.client.post("/api/music-room/internal/health", content=body, headers=headers)
            self.assertEqual(result.status_code, status)
        self.bot.send_message.assert_not_awaited()

    async def test_main_bot_bridge_cannot_forward_to_external_hosts(self):
        import os
        with patch.dict(os.environ, {"MUSIC_ROOM_INTERNAL_URL": "https://external.example"}):
            with self.assertRaises(ValueError):
                main_bridge.internal_endpoint()

    async def test_private_launcher_handler_only_matches_music_start_payloads(self):
        handlers = []
        main_bridge.register_music_room_handlers(SimpleNamespace(add_handler=handlers.append))
        launcher = handlers[0]
        valid = Update.de_json(telegram_update("/start mr_example", private=True), self.bot)
        other = Update.de_json(telegram_update("/start referral_123", private=True), self.bot)
        grouped = Update.de_json(telegram_update("/start mr_example"), self.bot)
        self.assertTrue(launcher.check_update(valid))
        self.assertFalse(launcher.check_update(other))
        self.assertFalse(launcher.check_update(grouped))
