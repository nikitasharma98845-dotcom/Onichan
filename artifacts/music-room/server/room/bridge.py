"""Authenticated local handoff from Onichan's one and only Telegram poller."""

import hashlib
import hmac
import json
import logging
import re
import time
from collections import OrderedDict

from fastapi import APIRouter, HTTPException, Request

from .config import settings

router = APIRouter()
logger = logging.getLogger(__name__)
_nonces: OrderedDict[str, float] = OrderedDict()


def verify_bridge(body: bytes, timestamp: str, nonce: str, signature: str):
    now = time.time()
    if (not settings.token or not re.fullmatch(r"\d{1,12}", timestamp)
            or abs(now - int(timestamp)) > 60
            or not re.fullmatch(r"[0-9a-f]{32}", nonce)
            or not re.fullmatch(r"[0-9a-f]{64}", signature)):
        raise HTTPException(401, "Invalid bot bridge authorization.")
    key = hmac.new(b"MusicRoomBridge", settings.token.encode(), hashlib.sha256).digest()
    data = timestamp.encode() + b"\n" + nonce.encode() + b"\n" + body
    expected = hmac.new(key, data, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, signature):
        raise HTTPException(401, "Invalid bot bridge authorization.")
    while _nonces and (next(iter(_nonces.values())) < now - 120 or len(_nonces) >= 4096):
        _nonces.popitem(last=False)
    if nonce in _nonces:
        raise HTTPException(401, "Replayed bot bridge request.")
    _nonces[nonce] = now


def validate_update(data: dict):
    if not isinstance(data, dict) or type(data.get("update_id")) is not int:
        raise ValueError("Invalid Telegram update.")
    message = data.get("message")
    if not isinstance(message, dict):
        raise ValueError("A music command message is required.")
    user, chat = message.get("from"), message.get("chat")
    if (not isinstance(user, dict) or type(user.get("id")) is not int or user["id"] <= 0
            or user.get("is_bot") is not False or not isinstance(chat, dict)
            or type(chat.get("id")) is not int
            or chat.get("type") not in ("private", "group", "supergroup")
            or type(message.get("message_id")) is not int
            or type(message.get("date")) is not int
            or not isinstance(message.get("text"), str)
            or not 0 < len(message["text"]) <= 1024):
        raise ValueError("Invalid music command message.")
    words = message["text"].split()
    command = words[0].split("@")[0].lower() if words else ""
    if command == "/start":
        if (chat["type"] != "private" or len(words) != 2
                or not re.fullmatch(r"mr_[A-Za-z0-9_-]{1,64}", words[1])):
            raise ValueError("Invalid Music Room launch command.")
    elif command not in {"/rsong", "/rplay", "/rpause", "/rresume", "/rskip", "/rlisteners", "/rend"}:
        raise ValueError("Unsupported music command.")


async def signed_json(request: Request) -> dict:
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > 32768:
            raise HTTPException(413, "Bot bridge message is too large.")
        body.extend(chunk)
    verify_bridge(bytes(body), request.headers.get("X-Music-Timestamp", ""),
                  request.headers.get("X-Music-Nonce", ""), request.headers.get("X-Music-Signature", ""))
    try:
        data = json.loads(body)
    except (ValueError, TypeError):
        raise HTTPException(400, "Invalid bridge message.") from None
    if not isinstance(data, dict):
        raise HTTPException(400, "Invalid bridge message.")
    return data


@router.post("/api/music-room/internal/health")
async def bot_health(request: Request):
    data = await signed_json(request)
    from .bot import runtime
    if runtime.status != "online" or not runtime.bot:
        raise HTTPException(503, "Music Room is reconnecting.")
    if type(data.get("bot_id")) is not int or data["bot_id"] != runtime.bot.id:
        raise HTTPException(403, "The Music Room bot identity does not match.")
    return {"ok": True}


@router.post("/api/music-room/internal/command")
async def bot_command(request: Request):
    data = await signed_json(request)
    try:
        validate_update(data)
    except (ValueError, TypeError):
        raise HTTPException(400, "Invalid or unsupported music command.") from None
    from .bot import runtime
    from .commands import dispatch_update
    if runtime.status != "online" or not runtime.bot:
        raise HTTPException(503, "Music Room is reconnecting to the main bot.")
    try:
        await dispatch_update(data, runtime.bot)
    except Exception as exc:
        logger.warning("Music Room command failed (%s); payload was not logged.", type(exc).__name__)
        raise HTTPException(503, "The music command could not finish. Please try again.") from None
    return {"ok": True}
