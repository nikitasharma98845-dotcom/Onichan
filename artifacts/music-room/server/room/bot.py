"""Dedicated Bot API polling lifecycle; never shares the Onichan bot session."""

import asyncio
import contextlib
import logging
import os
import time

from .config import COMMANDS, settings

logger = logging.getLogger(__name__)


class TelegramRuntime:
    def __init__(self):
        self.application = None
        self.status = "starting" if settings.token else "unconfigured"
        self.message = ("Connecting the dedicated Music Room bot."
                        if settings.token else
                        "Add MUSIC_ROOM_BOT_TOKEN in Secrets to connect a separate Telegram bot.")
        self.members: dict[tuple[int, int], tuple[float, bool, bool]] = {}
        self.probe_task = None
        self.conflicted = False

    async def start(self):
        if not settings.token:
            return
        if settings.conflicts_with_onichan:
            self.status = "error"
            self.message = "Music Room needs a separate bot token. The Onichan token cannot be reused."
            return
        if os.getenv("MUSIC_ROOM_DISABLE_POLLING") == "1":
            self.status = "stopped"
            self.message = "Telegram polling is disabled for this Music Room process."
            return
        try:
            from telegram import BotCommand
            from telegram.ext import ApplicationBuilder
            from .commands import register
            self.application = ApplicationBuilder().token(settings.token).concurrent_updates(False).build()
            register(self.application)
            self.application.add_error_handler(self.command_error)
            await self.application.initialize()
            settings.bot_username = self.application.bot.username or ""
            await self.application.start()
            await self.application.updater.start_polling(
                drop_pending_updates=False, timeout=25, bootstrap_retries=0,
                allowed_updates=["message", "my_chat_member"], error_callback=self.polling_error)
            self.status = "online"
            self.message = ("Telegram bot connected. Add it as a group admin and use /rsong [song]. "
                            "Rooms and queues reset when this server restarts.")
            with contextlib.suppress(Exception):
                await self.application.bot.set_my_commands([
                    BotCommand(item["command"], item["description"]) for item in COMMANDS])
            self.probe_task = asyncio.create_task(self.probe())
        except Exception as exc:
            self.status = "error"
            self.message = "Could not connect the Music Room bot. Check its dedicated token, then restart."
            logger.warning("Music Room bot startup failed (%s); credentials were not logged.",
                           type(exc).__name__)
            await self.stop(preserve_status=True)

    def polling_error(self, error):
        from telegram.error import Conflict
        if isinstance(error, Conflict):
            self.conflicted = True
            self.status = "error"
            self.message = "Another process is polling this Music Room token. Stop the other process."
        else:
            self.status = "starting"
            self.message = "Telegram connection interrupted; retrying automatically."

    async def command_error(self, update, context):
        logger.warning("A Music Room command failed (%s); retry from Telegram.",
                       type(context.error).__name__)
        if update and update.effective_message:
            with contextlib.suppress(Exception):
                await update.effective_message.reply_text(
                    "That action could not finish. Please try again in a moment.")

    async def probe(self):
        while True:
            await asyncio.sleep(45)
            if self.conflicted:
                continue
            try:
                await self.application.bot.get_me()
                self.status = "online"
                self.message = "Telegram bot connected. Use /rsong [song] in your group to open a room."
            except Exception:
                self.status = "starting"
                self.message = "Telegram connection interrupted; retrying automatically."

    async def membership(self, chat_id: int, uid: int) -> tuple[bool, bool]:
        key, now = (chat_id, uid), time.monotonic()
        cached = self.members.get(key)
        if cached and now < cached[0]:
            return cached[1], cached[2]
        if not self.application or self.status != "online":
            return False, False
        try:
            member = await self.application.bot.get_chat_member(chat_id, uid)
            admin = member.status in ("creator", "administrator")
            active = admin or member.status == "member" or (
                member.status == "restricted" and bool(getattr(member, "is_member", False)))
        except Exception:
            active = admin = False
        if len(self.members) > 4096:
            self.members = {k: value for k, value in self.members.items() if now < value[0]}
        self.members[key] = (now + (45 if active else 5), active, admin)
        return active, admin

    async def is_admin(self, chat_id: int, uid: int) -> bool:
        return (await self.membership(chat_id, uid))[1]

    async def is_member(self, chat_id: int, uid: int) -> bool:
        return (await self.membership(chat_id, uid))[0]

    async def notify(self, chat_id: int, text: str):
        if self.application:
            with contextlib.suppress(Exception):
                await self.application.bot.send_message(chat_id, text)

    async def stop(self, preserve_status: bool = False):
        if self.probe_task:
            self.probe_task.cancel()
            await asyncio.gather(self.probe_task, return_exceptions=True)
            self.probe_task = None
        if self.application:
            if self.application.updater and self.application.updater.running:
                with contextlib.suppress(Exception):
                    await self.application.updater.stop()
            if self.application.running:
                with contextlib.suppress(Exception):
                    await self.application.stop()
            with contextlib.suppress(Exception):
                await self.application.shutdown()
        if not preserve_status and settings.token:
            self.status = "stopped"
            self.message = "Music Room bot stopped."


runtime = TelegramRuntime()
