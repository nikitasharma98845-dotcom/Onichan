"""Onichan's verified custom emoji and native Telegram button presentation."""

import logging
import re
from telegram import CopyTextButton, InlineKeyboardButton, InlineKeyboardMarkup, WebAppInfo
from telegram.error import BadRequest

from .config import settings

logger = logging.getLogger(__name__)
EMOJI = {
    "music": ("5382360961313152917", "🎤"),
    "link": ("5271604874419647061", "🔗"),
    "spark": ("5368324170671202286", "✨"),
}


def emoji(name: str) -> str:
    ident, fallback = EMOJI[name]
    return f'<tg-emoji emoji-id="{ident}">{fallback}</tg-emoji>' if settings.premium_emojis else fallback


def button(text: str, *, style: str = "primary", icon: str = "music", **kwargs):
    return InlineKeyboardButton(
        text, style=style,
        icon_custom_emoji_id=EMOJI[icon][0] if settings.premium_emojis else None, **kwargs)


def room_buttons(room, *, player_url: str | None = None) -> InlineKeyboardMarkup:
    room.share_url = settings.room_link(room.room_id)
    launch = (button("Open Music Room", web_app=WebAppInfo(url=player_url))
              if player_url else button(
                  "Join Music Room" if settings.main_app_ready else "Open Player in Bot",
                  url=room.share_url))
    return InlineKeyboardMarkup([
        [launch],
        [button("Copy invite link", style="success", icon="link",
                copy_text=CopyTextButton(text=room.share_url))],
    ])


def _plain_keyboard(keyboard):
    if not keyboard:
        return None
    rows = []
    for row in keyboard.inline_keyboard:
        new_row = []
        for item in row:
            data = item.to_dict()
            data.pop("icon_custom_emoji_id", None)
            new_row.append(InlineKeyboardButton.de_json(data, None))
        rows.append(new_row)
    return InlineKeyboardMarkup(rows)


async def reply(message, html: str, *, reply_markup=None, **kwargs):
    try:
        return await message.reply_text(
            html, parse_mode="HTML", reply_markup=reply_markup, **kwargs)
    except BadRequest as exc:
        # Older capabilities must not make core room commands fail. Only retry
        # Telegram's explicit custom-emoji errors, never network or HTML errors.
        if not any(word in str(exc).lower() for word in
                   ("custom_emoji", "custom emoji", "emoji_id", "premium account", "premium required")):
            raise
        settings.premium_emojis = False
        logger.warning("Telegram custom emoji are unavailable; standard icons remain enabled.")
        plain = re.sub(r"<tg-emoji[^>]*>(.*?)</tg-emoji>", r"\1", html)
        return await message.reply_text(
            plain, parse_mode="HTML", reply_markup=_plain_keyboard(reply_markup), **kwargs)
