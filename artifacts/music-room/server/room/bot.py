"""Bot API client only. Onichan's existing process is the sole Telegram poller."""

import asyncio
import contextlib
import logging
import time

from .config import COMMANDS, settings

logger = logging.getLogger(__name__)


class TelegramRuntime:
    def __init__(self):
        self.bot = None
        self.status = "starting" if settings.token else "unconfigured"
        self.message = ("Connecting Music Room to the existing Onichan bot."
                        if settings.token else
                        "The existing bot's BOT_TOKEN is required.")
        self.members: dict[tuple[int, int], tuple[float, bool, bool]] = {}
        self.probe_task = None

    async def start(self):
        if not settings.token:
            return
        try:
            from telegram import Bot, BotCommand
            self.bot = Bot(settings.token)
            await self.bot.initialize()
            me = await self.bot.get_me()
            settings.bot_username = me.username or ""
            settings.main_app_ready = bool(me.has_main_web_app)
            self.status = "online"
            self.message = ("Music commands are part of your existing Onichan bot. "
                            "Use /rsong [song] in your group. "
                            "Rooms and queues reset when this server restarts.")
            try:
                existing = list(await self.bot.get_my_commands())
                names = {item.command for item in existing}
                for item in COMMANDS:
                    if item["command"] not in names and len(existing) < 100:
                        existing.append(BotCommand(item["command"], item["description"]))
                await self.bot.set_my_commands(existing)
            except Exception as exc:
                logger.warning("Music command menu could not be updated (%s).", type(exc).__name__)
            self.probe_task = asyncio.create_task(self.probe())
        except Exception as exc:
            self.status = "error"
            self.message = "Could not connect to the existing bot. Check BOT_TOKEN, then restart Music Room."
            logger.warning("Music Room bot startup failed (%s); credentials were not logged.",
                           type(exc).__name__)
            await self.stop(preserve_status=True)

    async def probe(self):
        while True:
            await asyncio.sleep(45)
            try:
                me = await self.bot.get_me()
                settings.main_app_ready = bool(me.has_main_web_app)
                self.status = "online"
                self.message = "Music commands are connected to your existing bot. Use /rsong [song] in your group."
            except Exception:
                self.status = "starting"
                self.message = "Telegram connection interrupted; retrying automatically."

    async def membership(self, chat_id: int, uid: int) -> tuple[bool, bool]:
        key, now = (chat_id, uid), time.monotonic()
        cached = self.members.get(key)
        if cached and now < cached[0]:
            return cached[1], cached[2]
        if not self.bot or self.status != "online":
            return False, False
        try:
            member = await self.bot.get_chat_member(chat_id, uid)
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
        if self.bot:
            with contextlib.suppress(Exception):
                await self.bot.send_message(chat_id, text)

    async def stop(self, preserve_status: bool = False):
        if self.probe_task:
            self.probe_task.cancel()
            await asyncio.gather(self.probe_task, return_exceptions=True)
            self.probe_task = None
        if self.bot:
            with contextlib.suppress(Exception):
                await self.bot.shutdown()
            self.bot = None
        if not preserve_status and settings.token:
            self.status = "stopped"
            self.message = "Music Room web service stopped. The main bot is separate."


runtime = TelegramRuntime()
