import importlib.util
import os
from pathlib import Path
from unittest.mock import patch

from flask import Flask
from telegram.error import BadRequest

from helpers import RoomCase, TOKEN, settings, update, rooms, signed
from room import commands, presentation
from room.config import Settings

entry_spec = importlib.util.spec_from_file_location(
    "music_entry_test", Path(__file__).resolve().parents[4] / "bot_src/modules/music_room_entry.py")
entry = importlib.util.module_from_spec(entry_spec)
entry_spec.loader.exec_module(entry)


class LaunchBehavior(RoomCase):
    async def test_direct_invite_opens_main_app_not_start_flow(self):
        message = update()
        await commands.rsong(message, type("Context", (), {"args": []})())
        reply = message.effective_message.reply_text.call_args
        buttons = reply.kwargs["reply_markup"].inline_keyboard
        self.assertIn("?startapp=music_", buttons[0][0].url)
        self.assertNotIn("?start=", buttons[0][0].url)
        self.assertEqual(buttons[0][0].style, "primary")
        self.assertEqual(buttons[0][0].icon_custom_emoji_id, presentation.EMOJI["music"][0])
        self.assertEqual(buttons[1][0].style, "success")
        self.assertEqual(buttons[1][0].copy_text.text, buttons[0][0].url)
        self.assertIn("<tg-emoji", reply.args[0])
        self.assertIn("directly", reply.args[0])

    async def test_disabled_main_app_labels_private_fallback_honestly(self):
        with patch.object(settings, "main_app_ready", False):
            room = self.room()
            button = commands.join_button(room).inline_keyboard[0][0]
            self.assertEqual(button.text, "Open Player in Bot")
            self.assertIn("?start=mr_", button.url)

    async def test_private_preview_or_internal_player_urls_are_never_shared(self):
        for url in (
            "", "http://music.example/room", "https://demo.replit.dev/music-room/room",
            "https://demo.repl.co/room", "https://replit.com/login",
            "https://localhost/room", "https://127.0.0.1/room", "https://10.0.0.1/room",
            "https://[::1]/room", "https://user:pass@music.example/room",
            "https://music.example/room?token=bad", "https://music.example/room#bad",
            "https://music.example:99999/room", "https://music.example:bad/room",
        ):
            with self.subTest(url=url), patch.object(settings, "public_url", url):
                with self.assertRaises(ValueError):
                    settings.launch_url("r_reference")
        with patch.object(settings, "public_url", "https://project.replit.app/music-room/room"):
            self.assertEqual(settings.launch_url("r_reference"),
                             "https://project.replit.app/music-room/room?room=r_reference")

    async def test_missing_public_url_fails_before_creating_a_broken_room(self):
        message = update()
        with patch.object(settings, "public_url", ""):
            await commands.rsong(message, type("Context", (), {"args": []})())
        self.assertFalse(rooms.rooms)
        self.assertIn("public player link", message.effective_message.reply_text.call_args.args[0])

    async def test_no_automatic_development_url_fallback(self):
        with patch.dict(os.environ, {"MUSIC_ROOM_PUBLIC_URL": "", "REPLIT_DEV_DOMAIN": "demo.replit.dev"}):
            self.assertEqual(Settings(token=TOKEN).public_url, "")

    async def test_direct_main_app_auth_joins_without_private_room_query(self):
        room = self.room()
        with self.client.websocket_connect(settings.websocket_path) as connection:
            connection.send_json({"type": "join", "initData": signed(7, "music_" + room.room_id)})
            self.assertEqual(connection.receive_json()["room_id"], room.room_id)
            self.assertEqual(connection.receive_json()["type"], "listeners")

    async def test_premium_capability_failure_does_not_break_room_buttons(self):
        room = self.room()
        message = update().effective_message
        message.reply_text.side_effect = [BadRequest("CUSTOM_EMOJI_NOT_ALLOWED"), None]
        await presentation.reply(
            message, presentation.emoji("music") + " <b>Music</b>",
            reply_markup=commands.join_button(room))
        calls = message.reply_text.call_args_list
        self.assertEqual(len(calls), 2)
        self.assertNotIn("<tg-emoji", calls[1].args[0])
        self.assertIsNone(calls[1].kwargs["reply_markup"].inline_keyboard[0][0].icon_custom_emoji_id)
        self.assertEqual(calls[1].kwargs["reply_markup"].inline_keyboard[0][0].style, "primary")
        self.assertFalse(settings.premium_emojis)

    async def test_unrelated_telegram_errors_are_not_silently_hidden(self):
        message = update().effective_message
        message.reply_text.side_effect = BadRequest("Can't parse entities")
        with self.assertRaises(BadRequest):
            await presentation.reply(message, "<b>Test</b>")
        self.assertEqual(message.reply_text.await_count, 1)

    async def test_public_config_distinguishes_main_app_and_player_url(self):
        response = self.client.get("/api/music-room/config").json()
        self.assertEqual(response["launch_mode"], "direct")
        self.assertTrue(response["main_app_ready"])
        self.assertEqual(response["public_app_url"], "https://music.example/music-room/room")
        self.assertNotIn(TOKEN, str(response))

    async def test_existing_bot_home_routes_only_music_start_parameters(self):
        app = Flask("entry-test")
        entry.register_music_entry_redirect(app)
        app.add_url_rule("/", "home", view_func=lambda: "<html><head></head><body>Original homepage</body></html>")
        app.add_url_rule("/api/status", "status", view_func=lambda: {"ok": True})
        client = app.test_client()
        valid = client.get("/?tgWebAppStartParam=music_r_example123")
        self.assertEqual(valid.status_code, 302)
        self.assertEqual(valid.location, "/music-room/room?room=r_example123")
        normal = client.get("/")
        self.assertIn(b"Original homepage", normal.data)
        self.assertIn(b"data-onichan-music-entry", normal.data)
        self.assertEqual(client.get("/?tgWebAppStartParam=referral_123").status_code, 200)
        self.assertEqual(client.get("/?tgWebAppStartParam=https://evil.example").status_code, 200)
        self.assertEqual(client.get("/api/status?tgWebAppStartParam=music_r_example123").status_code, 200)
