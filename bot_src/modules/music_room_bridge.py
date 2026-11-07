"""Music commands in Onichan's existing poller; the web service owns room state."""

import hashlib
import hmac
import json
import logging
import os
import re
import secrets
import time
from urllib.parse import urlsplit

import httpx
from telegram import Update
from telegram.ext import Application, CommandHandler, ContextTypes, filters

logger = logging.getLogger(__name__)
MUSIC_COMMANDS = ("rsong", "rplay", "rpause", "rresume", "rskip", "rlisteners", "rend")
ROOM_START = re.compile(r"^/start(?:@\w+)?\s+mr_[A-Za-z0-9_-]{1,64}\s*$", re.I)


def sign_request(token: str, body: bytes, timestamp: str, nonce: str) -> str:
    key = hmac.new(b"MusicRoomBridge", token.encode(), hashlib.sha256).digest()
    data = timestamp.encode() + b"\n" + nonce.encode() + b"\n" + body
    return hmac.new(key, data, hashlib.sha256).hexdigest()


def command_payload(update: Update) -> dict:
    message, user, chat = update.effective_message, update.effective_user, update.effective_chat
    if not message or not user or user.is_bot or not chat or not message.text:
        raise ValueError("Send this command as a Telegram user.")
    if len(message.text) > 1024:
        raise ValueError("Use a song name or YouTube link under 200 characters.")
    data = {
        "message_id": message.message_id, "date": int(message.date.timestamp()),
        "text": message.text,
        "from": {"id": user.id, "is_bot": False, "first_name": user.first_name},
        "chat": {"id": chat.id, "type": chat.type},
    }
    if user.username:
        data["from"]["username"] = user.username
    if chat.title:
        data["chat"]["title"] = chat.title
    if message.message_thread_id:
        data["message_thread_id"] = message.message_thread_id
    return {"update_id": update.update_id, "message": data}


def internal_endpoint() -> str:
    base = os.getenv("MUSIC_ROOM_INTERNAL_URL", "http://127.0.0.1:22874").rstrip("/")
    parsed = urlsplit(base)
    if (parsed.scheme != "http" or parsed.hostname not in ("127.0.0.1", "localhost", "::1")
            or parsed.username or parsed.password or parsed.query or parsed.fragment
            or parsed.path not in ("", "/")):
        raise ValueError("Music Room must use the local web service.")
    return base + "/api/music-room/internal/command"


async def _signed_post(bot, payload: dict, *, health=False):
    body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode()
    timestamp, nonce = str(int(time.time())), secrets.token_hex(16)
    headers = {
        "Content-Type": "application/json", "X-Music-Timestamp": timestamp,
        "X-Music-Nonce": nonce, "X-Music-Signature": sign_request(bot.token, body, timestamp, nonce),
    }
    endpoint = internal_endpoint()
    if health:
        endpoint = endpoint.removesuffix("/command") + "/health"
    async with httpx.AsyncClient(timeout=3 if health else 40, trust_env=False) as client:
        response = await client.post(endpoint, content=body, headers=headers)
        response.raise_for_status()
        if response.json().get("ok") is not True:
            raise ValueError("The Music Room service could not finish this command.")


async def check_music_room_service(bot):
    try:
        await _signed_post(bot, {"bot_id": bot.id}, health=True)
        print("[Music Room] Existing bot connected to the shared player service.")
    except Exception as exc:
        logger.warning("Music Room service not ready at startup (%s); commands can retry.",
                       type(exc).__name__)


async def forward_music_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    try:
        await _signed_post(context.bot, command_payload(update))
    except ValueError as exc:
        if update.effective_message:
            await update.effective_message.reply_text(str(exc))
    except Exception as exc:
        # Do not log the signed payload, headers or Telegram token.
        logger.warning("Music Room handoff failed (%s).", type(exc).__name__)
        if update.effective_message:
            await update.effective_message.reply_text(
                "Music Room is reconnecting. Please try this command again in a moment.")


def register_music_room_handlers(application: Application) -> None:
    # Register before the normal /start handler. Other /start payloads are untouched.
    application.add_handler(CommandHandler(
        "start", forward_music_command, filters=filters.ChatType.PRIVATE & filters.Regex(ROOM_START)))
    application.add_handler(CommandHandler(MUSIC_COMMANDS, forward_music_command))
    print("[Music Room] Commands registered in the existing bot; no extra Telegram poller.")
