"""Telegram group commands for the same in-memory rooms used by the Mini App."""

from html import escape
from types import SimpleNamespace

from telegram import InlineKeyboardMarkup, LinkPreviewOptions, Update
from telegram.ext import ContextTypes

from . import web
from .config import settings
from .manager import Room, rooms
from .presentation import emoji, reply, room_buttons
from .rate_limit import limits
from .youtube import SearchError, search_track


def join_button(room: Room) -> InlineKeyboardMarkup:
    return room_buttons(room)


async def group_only(update: Update) -> bool:
    if not update.effective_message:
        return False
    if (not update.effective_chat or update.effective_chat.type not in ("group", "supergroup")
            or not update.effective_user or update.effective_user.is_bot):
        await update.effective_message.reply_text(
            "Add me to a Telegram group, then send /rsong followed by a song name.")
        return False
    return True


async def get_room(update: Update, create: bool = False) -> Room | None:
    if not await group_only(update):
        return None
    chat, user = update.effective_chat, update.effective_user
    if create:
        try:
            settings.public_player_url()
        except ValueError as exc:
            await update.effective_message.reply_text(
                f"Music Room needs a public player link before sharing rooms.\n{exc}")
            return None
        try:
            room = rooms.get_or_create(chat.id, user.id, chat.title or "Group Music Room")
        except ValueError as exc:
            await update.effective_message.reply_text(str(exc))
            return None
        room.share_url = settings.room_link(room.room_id)
        return room
    room = rooms.rooms.get(rooms.by_chat.get(chat.id, ""))
    if not room:
        await update.effective_message.reply_text("No room is open. Start one with /rsong [song].")
    return room


async def enqueue(room: Room, query: str, uid: int, name: str) -> str:
    if len(query) > 200:
        return "Use a song name or YouTube link under 200 characters."
    if not limits.allow("add", uid, 3):
        return "You can add up to 3 songs per minute. Please wait."
    try:
        track = await search_track(query, name)
        if not track:
            return "No playable song found. Try /rplay with another search."
        position = rooms.add(room, track)
        await web.push_state(room)
    except (SearchError, ValueError) as exc:
        return str(exc)
    return (f"Now playing: {track.title}" if position == 0
            else f"Added to queue #{position}: {track.title}")


async def rsong(update: Update, context: ContextTypes.DEFAULT_TYPE):
    room = await get_room(update, create=True)
    if not room:
        return
    query = " ".join(context.args).strip()
    if query:
        user = update.effective_user
        status = await enqueue(room, query, user.id, user.first_name or "Listener")
    else:
        current = room.current()
        status = f"Current song: {current.title}" if current else "Room is ready. Add a song with /rplay."
    hint = ("Tap Join Music Room to open the player directly in Telegram. Enable sound once to listen."
            if settings.main_app_ready else
            "Tap Open Player in Bot, then Open Music Room. "
            "The bot owner can enable direct joins with the Main Mini App setting in BotFather.")
    await reply(update.effective_message,
        f"{emoji('music')} <b>ONICHAN MUSIC ROOM</b>\n"
        f"<b>{escape(room.chat_title)}</b>\n\n{escape(status)}\n\n"
        f"{emoji('spark')} {escape(hint)}",
        reply_markup=join_button(room),
        link_preview_options=LinkPreviewOptions(is_disabled=True),
    )


async def rplay(update: Update, context: ContextTypes.DEFAULT_TYPE):
    room = await get_room(update, create=True)
    if not room:
        return
    query = " ".join(context.args).strip()
    if not query:
        text = "Usage: /rplay song name or YouTube video link"
    else:
        user = update.effective_user
        text = await enqueue(room, query, user.id, user.first_name or "Listener")
    await reply(update.effective_message,
        f"{emoji('music')} <b>Music queue</b>\n\n{escape(text)}",
        reply_markup=join_button(room))


async def rlisteners(update: Update, _context: ContextTypes.DEFAULT_TYPE):
    room = await get_room(update)
    if not room:
        return
    listeners = sorted(room.listeners.values(), key=lambda entry: entry["joined_at"])
    lines = [f"{emoji('spark')} <b>Listening now: {len(listeners)}</b>"]
    for person in listeners[:40]:
        username = f" @{escape(person['username'])}" if person.get("username") else ""
        host = " · host" if person["id"] == room.host_id else ""
        lines.append(f"{escape(person['first_name'])}{username} · <code>{person['id']}</code>{host}")
        if sum(map(len, lines)) > 3200:
            lines.append("Open the room for the full listener list.")
            break
    if not listeners:
        lines.append("Nobody has opened the player yet.")
    await reply(update.effective_message, "\n".join(lines), reply_markup=join_button(room))


async def control(update: Update, _context: ContextTypes.DEFAULT_TYPE):
    room = await get_room(update)
    if not room:
        return
    if not await web.can_control(room, update.effective_user.id):
        await update.effective_message.reply_text(
            "Only the room host or a group admin can control playback.")
        return
    command = update.effective_message.text.split()[0].split("@")[0].lower()
    if command == "/rend":
        await web.close_room(room)
        await update.effective_message.reply_text("Room ended. Use /rsong to start a new room.")
        return
    if not room.current():
        await update.effective_message.reply_text("The queue is empty. Add a song with /rplay.")
        return
    if command == "/rpause":
        rooms.pause(room)
        text = "Paused for everyone."
    elif command == "/rresume":
        rooms.resume(room)
        text = "Playback resumed."
    else:
        rooms.skip(room)
        text = "Skipped to the next song." if room.current() else "Queue finished. Add another song."
    await web.push_state(room)
    await reply(update.effective_message,
        f"{emoji('music')} <b>{escape(text)}</b>", reply_markup=join_button(room))


async def help_command(update: Update, _context: ContextTypes.DEFAULT_TYPE):
    await update.effective_message.reply_text(
        "Music Room — listen together in your Telegram group.\n\n"
        "/rsong [song] — open a room and get its link\n"
        "/rplay song — add music to the queue\n"
        "/rpause · /rresume · /rskip — host/admin controls\n"
        "/rlisteners — see who is listening\n"
        "/rend — close the room (host/admin)\n\n"
        "Add this bot as a group admin so it can verify listeners. "
        "Join Music Room opens the Main Mini App directly when enabled. "
        "Each listener enables audio once. "
        "Rooms reset when the server restarts."
    )


async def launch_room(update: Update, context):
    room_id = context.args[0][3:]
    room = rooms.rooms.get(room_id)
    if not room:
        await update.effective_message.reply_text(
            "This room has ended. Use /rsong in your group to create another.")
        return
    if not web.is_member or not await web.is_member(room.chat_id, update.effective_user.id):
        await update.effective_message.reply_text("Join the Telegram group before opening its music room.")
        return
    try:
        url = settings.launch_url(room.room_id)
    except ValueError as exc:
        await update.effective_message.reply_text(str(exc))
        return
    await reply(update.effective_message,
        f"{emoji('music')} <b>{escape(room.chat_title)}</b>\n"
        "Open the shared player below. No Replit account is needed for the published app.",
        reply_markup=room_buttons(room, player_url=url))


async def dispatch_update(data: dict, bot):
    """Called only after the main poller's signed handoff has been verified."""
    update = Update.de_json(data, bot)
    words = update.effective_message.text.split()
    command = words[0].split("@")[0].lower()
    context = SimpleNamespace(args=words[1:])
    if command == "/start":
        await launch_room(update, context)
    else:
        handler = {"/rsong": rsong, "/rplay": rplay, "/rlisteners": rlisteners,
                   "/rpause": control, "/rresume": control, "/rskip": control, "/rend": control}[command]
        await handler(update, context)
