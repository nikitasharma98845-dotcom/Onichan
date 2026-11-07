import os
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from helpers import RoomCase, TOKEN, main_bridge, track, update
from room import commands, web
from room.bot import TelegramRuntime
from room.config import settings
from room.manager import RoomManager, rooms
from room.rate_limit import limits


class BotBehavior(RoomCase):
    async def test_rsong_creates_reuses_room_starts_song_and_returns_link(self):
        message = update("/rsong test")
        context = SimpleNamespace(args=["test"])
        with patch.object(commands, "search_track", AsyncMock(return_value=track(title="<song>"))):
            await commands.rsong(message, context)
        room = rooms.rooms[rooms.by_chat[-100]]
        self.assertEqual(room.status, "playing")
        reply = message.effective_message.reply_text.call_args
        self.assertEqual(reply.kwargs["reply_markup"].inline_keyboard[0][0].url,
                         f"https://t.me/music_room_test_bot?startapp=music_{rooms.by_chat[-100]}&mode=fullscreen")
        self.assertIn("&lt;song&gt;", reply.args[0])
        self.assertEqual(reply.kwargs["reply_markup"].inline_keyboard[0][0].url, room.share_url)
        await commands.rsong(message, SimpleNamespace(args=[]))
        self.assertEqual(len(rooms.rooms), 1)

    async def test_rsong_search_failure_still_returns_room_link(self):
        message = update("/rsong nothing")
        with patch.object(commands, "search_track", AsyncMock(return_value=None)):
            await commands.rsong(message, SimpleNamespace(args=["nothing"]))
        text = message.effective_message.reply_text.call_args.args[0]
        self.assertIn("No playable song", text)
        markup = message.effective_message.reply_text.call_args.kwargs["reply_markup"]
        self.assertIn("https://t.me/", markup.inline_keyboard[0][0].url)

    async def test_private_commands_do_not_create_group_rooms(self):
        message = update(chat_type="private")
        await commands.rsong(message, SimpleNamespace(args=[]))
        self.assertFalse(rooms.rooms)
        self.assertIn("Telegram group", message.effective_message.reply_text.call_args.args[0])

    async def test_rplay_adds_to_existing_queue_and_shares_add_rate_limit(self):
        room = self.room()
        message = update("/rplay next")
        with patch.object(commands, "search_track", AsyncMock(return_value=track("bbbbbbbbbbb"))):
            await commands.rplay(message, SimpleNamespace(args=["next"]))
        self.assertEqual(room.queue[1].id, "bbbbbbbbbbb")
        limits.allow("add", 7, 3)
        limits.allow("add", 7, 3)
        with patch.object(commands, "search_track", AsyncMock()) as search:
            result = await commands.enqueue(room, "limited", 7, "Host")
            self.assertIn("3 songs", result)
            search.assert_not_awaited()

    async def test_host_pause_resume_skip_end_and_guest_denial(self):
        room = self.room()
        rooms.add(room, track("bbbbbbbbbbb"))
        await commands.control(update("/rpause", uid=9), None)
        self.assertEqual(room.status, "playing")
        await commands.control(update("/rpause"), None)
        self.assertEqual(room.status, "paused")
        await commands.control(update("/rresume"), None)
        self.assertEqual(room.status, "playing")
        await commands.control(update("/rskip"), None)
        self.assertEqual(room.current().id, "bbbbbbbbbbb")
        await commands.control(update("/rend"), None)
        self.assertNotIn(room.room_id, rooms.rooms)
        self.assertNotIn(room.chat_id, rooms.by_chat)

    async def test_group_admin_controls_and_listener_list(self):
        room = self.room()
        web.is_admin.return_value = True
        await commands.control(update("/rpause", uid=9), None)
        self.assertEqual(room.status, "paused")
        room.listeners[7] = {
            "id": 7, "first_name": "<Host>", "username": "test_host", "joined_at": 1,
        }
        message = update("/rlisteners")
        await commands.rlisteners(message, None)
        text = message.effective_message.reply_text.call_args.args[0]
        self.assertIn("&lt;Host&gt;", text)
        self.assertIn("@test_host", text)
        self.assertIn("<code>7</code>", text)

    async def test_all_requested_command_handlers_are_registered(self):
        app = SimpleNamespace(add_handler=lambda handler: handlers.append(handler))
        handlers = []
        main_bridge.register_music_room_handlers(app)
        names = set().union(*(handler.commands for handler in handlers))
        self.assertTrue({"rsong", "rplay", "rpause", "rresume", "rskip", "rlisteners", "rend"} <= names)

    async def test_queue_is_bounded_and_closed_room_cannot_be_mutated(self):
        manager = RoomManager()
        room = manager.get_or_create(-10, 1)
        for _ in range(50):
            manager.add(room, track())
        with self.assertRaises(ValueError):
            manager.add(room, track())
        manager.skip(room)
        manager.add(room, track("bbbbbbbbbbb"))
        self.assertEqual(len(room.queue), 50)
        manager.close(room)
        with self.assertRaises(ValueError):
            manager.add(room, track())

    async def test_missing_token_does_not_start_client(self):
        with patch.object(settings, "token", ""):
            runtime = TelegramRuntime()
            await runtime.start()
            self.assertEqual(runtime.status, "unconfigured")
            self.assertIsNone(runtime.bot)

    async def test_existing_bot_client_preserves_menu_and_has_no_poller(self):
        from telegram import BotCommand
        bot = SimpleNamespace(
            username="existing_bot", initialize=AsyncMock(), shutdown=AsyncMock(),
            get_my_commands=AsyncMock(return_value=[BotCommand("help", "Existing help")]),
            set_my_commands=AsyncMock(), get_me=AsyncMock(return_value=SimpleNamespace(
                username="existing_bot", has_main_web_app=True)))
        with patch("telegram.Bot", return_value=bot) as factory:
            runtime = TelegramRuntime()
            await runtime.start()
            self.assertEqual(runtime.status, "online")
            factory.assert_called_once_with(TOKEN)
            menu = bot.set_my_commands.call_args.args[0]
            self.assertEqual(menu[0].command, "help")
            self.assertTrue({"rsong", "rplay", "rend"} <= {item.command for item in menu})
            self.assertFalse(hasattr(runtime, "application"))
            self.assertFalse(hasattr(runtime, "updater"))
            await runtime.stop()
            bot.shutdown.assert_awaited_once()

    async def test_separate_music_token_is_not_used(self):
        from room.config import Settings
        with patch.dict(os.environ, {"BOT_TOKEN": TOKEN, "MUSIC_ROOM_BOT_TOKEN": "unused-test-token"}):
            self.assertEqual(Settings().token, TOKEN)
