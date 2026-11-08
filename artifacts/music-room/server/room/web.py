import asyncio
import contextlib
import json
import logging
import re
from contextlib import asynccontextmanager
from dataclasses import asdict
from pathlib import Path
from typing import Awaitable, Callable

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field

from .auth import InitDataError, verify_init_data
from .audio_links import audio_track, validate_audio_url
from .bridge import router as bridge_router
from .config import COMMANDS, settings
from .manager import Room, now_ms, rooms
from .rate_limit import limits
from .youtube import SearchError, VIDEO_ID, search_track, search_tracks
from .spotify_imports import imports
from .spotify_provider import SpotifyError
from .spotify_routes import router as spotify_router

DIST_DIR = Path(__file__).resolve().parents[2] / "dist" / "public"
notify: Callable[[int, str], Awaitable] | None = None
is_admin: Callable[[int, int], Awaitable[bool]] | None = None
is_member: Callable[[int, int], Awaitable[bool]] | None = None
sockets: dict[str, dict[int, set[WebSocket]]] = {}
inflight: dict[tuple[str, int, str], tuple[str, asyncio.Task]] = {}
log = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    from .bot import runtime
    global notify, is_admin, is_member
    notify, is_admin, is_member = runtime.notify, runtime.is_admin, runtime.is_member
    tasks = [asyncio.create_task(runtime.start()), asyncio.create_task(watchdog())]
    try:
        yield
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        await runtime.stop()
        for room in list(rooms.rooms.values()):
            await close_room(room)


app = FastAPI(title="Music Room", lifespan=lifespan, docs_url=None, redoc_url=None,
              openapi_url=None)
app.include_router(bridge_router)
app.include_router(spotify_router)


@app.exception_handler(SpotifyError)
async def spotify_error(_request, exc: SpotifyError):
    headers = {"Retry-After": str(exc.retry_after)} if exc.retry_after else None
    return JSONResponse({"detail": str(exc)}, status_code=exc.status, headers=headers)


@app.middleware("http")
async def response_headers(request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    # YouTube requires an origin referrer; no-referrer causes player error 153.
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    if not request.url.path.startswith(settings.prefix + "/assets/"):
        response.headers["Cache-Control"] = "no-store"
    return response


@app.get(settings.prefix + "/health")
async def health():
    return {"ok": True, "rooms": len(rooms.rooms)}


@app.get("/api/music-room/config")
async def public_config():
    from .bot import runtime
    missing = [] if settings.token else ["BOT_TOKEN"]
    public_url = None
    try:
        public_url = settings.public_player_url()
    except ValueError:
        missing.append("MUSIC_ROOM_PUBLIC_URL")
    return {
        "configured": not missing,
        "bot_status": runtime.status,
        "bot_username": settings.bot_username or None,
        "message": runtime.message,
        "missing_settings": missing,
        "commands": COMMANDS,
        "active_rooms": len(rooms.rooms),
        "websocket_path": settings.websocket_path,
        "room_path": settings.prefix + "/room",
        "public_app_url": public_url,
        "launch_mode": "direct" if settings.main_app_ready else "private",
        "main_app_ready": settings.main_app_ready,
        "premium_emojis": settings.premium_emojis,
    }


async def can_control(room: Room, uid: int) -> bool:
    try:
        if not is_member or not await is_member(room.chat_id, uid):
            return False
        if uid == room.host_id:
            return True
        return bool(is_admin and await is_admin(room.chat_id, uid))
    except Exception:
        return False


async def authenticated_room(init_data: str, room_id: str | None = None) -> tuple[Room, dict]:
    try:
        info = verify_init_data(init_data, settings.token)
    except InitDataError as exc:
        raise HTTPException(401, str(exc)) from None
    signed_room = info["room_id"] or ""
    # Main Mini App is shared with the existing Onichan homepage. The
    # namespace selects music without mistaking another feature's launch data.
    if signed_room.startswith("music_"):
        signed_room = signed_room[6:]
    if signed_room and room_id and signed_room != room_id:
        raise HTTPException(403, "The room reference does not match the Telegram launch.")
    reference = signed_room or room_id or ""
    if not isinstance(reference, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", reference):
        raise HTTPException(404, "Open the room using its Telegram join link.")
    room = rooms.rooms.get(reference)
    if not room:
        raise HTTPException(404, "This room has ended. Create another with /rsong.")
    user = info["user"]
    try:
        member = bool(is_member and await is_member(room.chat_id, user["id"]))
    except Exception:
        member = False
    if not member:
        raise HTTPException(403, "Join the Telegram group before opening its room.")
    return room, user


class SearchInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    init_data: str = Field(alias="initData", min_length=1, max_length=16384)
    query: str = Field(min_length=1, max_length=200)
    room_id: str | None = Field(default=None, alias="roomId", pattern=r"^[A-Za-z0-9_-]{1,64}$")


@app.post("/api/music-room/search")
async def music_search(body: SearchInput):
    _room, user = await authenticated_room(body.init_data, body.room_id)
    if not limits.allow("search", user["id"], 10):
        raise HTTPException(429, "Please wait a minute before searching again.",
                            headers={"Retry-After": "60"})
    try:
        tracks = await search_tracks(body.query.strip(), user["first_name"])
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from None
    except SearchError as exc:
        raise HTTPException(503, str(exc)) from None
    return {"tracks": [asdict(track) for track in tracks]}

class AudioLinkInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    init_data: str = Field(alias="initData", min_length=1, max_length=16384)
    room_id: str = Field(alias="roomId", pattern=r"^[A-Za-z0-9_-]{1,64}$")
    url: str = Field(min_length=1, max_length=1400)
    can_share: bool = Field(strict=True)


@app.post("/api/music-room/audio/validate")
async def validate_music_audio(body: AudioLinkInput):
    _room, user = await authenticated_room(body.init_data, body.room_id)
    if not limits.allow("audio_validate", user["id"], 10):
        raise HTTPException(429, "Please wait a minute before checking another audio link.",
                            headers={"Retry-After": "60"})
    if body.can_share is not True:
        raise HTTPException(400, "Confirm that you can share this audio with the room.")
    try:
        return {"url": await validate_audio_url(body.url)}
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from None


async def broadcast(room_id: str, msg: dict):
    for conns in list(sockets.get(room_id, {}).values()):
        for ws in list(conns):
            try:
                await ws.send_json(msg)
            except (WebSocketDisconnect, RuntimeError, OSError):
                conns.discard(ws)


async def push_state(room: Room):
    await broadcast(room.room_id, room.snapshot())


async def push_listeners(room: Room):
    await broadcast(room.room_id, {
        "type": "listeners", "host_id": room.host_id,
        "listeners": sorted(room.listeners.values(), key=lambda u: u["joined_at"]),
    })


async def close_room(room: Room):
    rooms.close(room)
    imports.cleanup()
    for key, (_fingerprint, task) in list(inflight.items()):
        if key[0] == room.room_id:
            task.cancel()
    await broadcast(room.room_id, {"type": "closed"})
    connections = sockets.pop(room.room_id, {})
    room.listeners.clear()
    for conns in connections.values():
        for ws in list(conns):
            with contextlib.suppress(WebSocketDisconnect, RuntimeError, OSError):
                await ws.close(code=1000)


async def toast(ws: WebSocket, text: str):
    await ws.send_json({"type": "toast", "text": text})


async def require_member(room: Room, uid: int):
    if rooms.rooms.get(room.room_id) is not room:
        raise ValueError("This room has ended. Create another with /rsong.")
    try:
        member = bool(is_member and await is_member(room.chat_id, uid))
    except Exception:
        member = False
    if not member:
        raise ValueError("Group membership could not be confirmed. Reopen the room from your group.")
    if rooms.rooms.get(room.room_id) is not room:
        raise ValueError("This room has ended. Create another with /rsong.")


async def handle_message(ws: WebSocket, room: Room, user: dict, msg: dict):
    uid, kind = user["id"], msg.get("type")
    if kind != "ping":
        await require_member(room, uid)
    if kind == "ping":
        await ws.send_json({"type": "pong", "t0": msg.get("t0"), "server_now": now_ms()})
    elif kind == "ended":
        cur = room.current()
        playback_id = msg.get("playback_id")
        if (cur and room.status == "playing" and isinstance(playback_id, str)
                and msg.get("entry_id") == cur.entry_id
                and room.position() >= cur.duration_sec - 1
                and rooms.skip(room, playback_id=playback_id, natural=True)):
            await push_state(room)
    elif kind == "embed_error":
        cur, playback_id = room.current(), msg.get("playback_id")
        if (cur and cur.media_type == "video" and msg.get("code") in (100, 101, 150)
                and isinstance(playback_id, str) and msg.get("entry_id") == cur.entry_id
                and await can_control(room, uid)
                and rooms.skip(room, playback_id=playback_id, unavailable=True)):
            await push_state(room)
            await toast(ws, "YouTube does not allow this track in the room. Skipped.")
    elif kind == "add_audio":
        if not limits.allow("add", uid, 3):
            raise ValueError("You can add up to 3 songs per minute. Please wait.")
        track = await audio_track(msg, user["first_name"])
        await require_member(room, uid)
        position = rooms.add(room, track)
        entry_id = room.queue[room.index + position].entry_id
        await push_state(room)
        return {"message": "Audio confirmed in the queue.", "entry_id": entry_id}
    elif kind == "add":
        video_id = msg.get("video_id")
        query = msg.get("query", "")
        if video_id is not None:
            if not isinstance(video_id, str) or not VIDEO_ID.fullmatch(video_id):
                raise ValueError("Choose a valid YouTube search result.")
            query = f"https://www.youtube.com/watch?v={video_id}"
        if not isinstance(query, str) or not 0 < len(query.strip()) <= 200:
            raise ValueError("Enter a song name or a YouTube video link.")
        if not limits.allow("add", uid, 3):
            raise ValueError("You can add up to 3 songs per minute. Please wait.")
        try:
            track = await search_track(query.strip(), user["first_name"])
        except SearchError as exc:
            raise ValueError(str(exc)) from None
        if not track:
            raise ValueError("No playable song found. Try another search.")
        await require_member(room, uid)
        position = rooms.add(room, track)
        entry_id = room.queue[room.index + position].entry_id
        await push_state(room)
        return {"message": "Song confirmed in the queue.", "entry_id": entry_id}
    elif kind == "control":
        if not await can_control(room, uid):
            raise ValueError("Only the room host or a group admin can control playback.")
        if rooms.rooms.get(room.room_id) is not room:
            raise ValueError("This room has ended. Create another with /rsong.")
        action = msg.get("action")
        if ("request_id" in msg and action in ("pause", "resume", "skip", "previous", "seek")
                and msg.get("playback_id") != room.playback_id):
            raise ValueError("Playback changed. Review the current song and try again.")
        if action == "pause":
            if not room.current():
                raise ValueError("There is no song to pause.")
            rooms.pause(room)
        elif action == "resume":
            if not room.current():
                raise ValueError("There is no song to resume.")
            rooms.resume(room)
        elif action == "skip":
            rooms.skip(room)
        elif action == "previous":
            rooms.previous(room)
        elif action == "shuffle":
            rooms.set_shuffle(room, msg.get("enabled"))
        elif action == "repeat":
            rooms.set_repeat(room, msg.get("mode"))
        elif action == "seek":
            sec = msg.get("sec")
            if isinstance(sec, bool) or not isinstance(sec, (int, float)):
                raise ValueError("Choose a valid playback position.")
            rooms.seek(room, float(sec))
        else:
            raise ValueError("Unknown playback control.")
        await push_state(room)
        return {"message": "Playback updated."}
    elif kind == "queue":
        if not await can_control(room, uid):
            raise ValueError("Only the room host or a group admin can edit the queue.")
        if rooms.rooms.get(room.room_id) is not room:
            raise ValueError("This room has ended. Create another with /rsong.")
        if type(msg.get("version")) is not int or msg["version"] != room.version:
            raise ValueError("The queue changed. Review the latest order and try again.")
        action = msg.get("action")
        if action == "clear" and msg.get("confirm") is not True:
            raise ValueError("Confirm before clearing upcoming songs. The current song will keep playing.")
        rooms.edit_queue(room, action, msg.get("entry_id"), msg.get("position"))
        await push_state(room)
        return {"message": "Upcoming queue updated."}
    else:
        raise ValueError("Unknown room action.")


async def dispatch_request(ws: WebSocket, room: Room, user: dict, msg: dict):
    """Correlate requests; successful receipts and in-flight work survive reconnects."""
    request_id = msg.get("request_id")
    if not isinstance(request_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", request_id):
        await toast(ws, "Invalid request reference. Please retry.")
        return
    key = (room.room_id, user["id"], request_id)
    fingerprint = json.dumps({k: v for k, v in msg.items() if k != "request_id"},
                             sort_keys=True, separators=(",", ":"))
    response = {"type": "ack", "request_id": request_id, "ok": False, "message": ""}
    try:
        if msg.get("type") not in ("add", "add_audio", "control", "queue"):
            raise ValueError("Unknown room request.")
        await require_member(room, user["id"])
        cached = room.receipts.get((user["id"], request_id))
        if cached:
            if cached[0] != fingerprint:
                raise ValueError("This request reference was already used for a different action.")
            await ws.send_json(cached[1])
            return
        existing = inflight.get(key)
        if existing and existing[0] != fingerprint:
            raise ValueError("A different action is already using this request reference.")
        if existing is None:
            if (len(inflight) >= 128 or
                    sum(k[:2] == key[:2] for k in inflight) >= 4):
                raise ValueError("Too many pending room requests. Wait for the current request.")

            async def execute():
                try:
                    result = await handle_message(ws, room, user, msg) or {}
                    ack = {**response, **result, "ok": True}
                    room.receipts[(user["id"], request_id)] = (fingerprint, ack)
                    while len(room.receipts) > 256:
                        room.receipts.popitem(last=False)
                    return ack
                except ValueError as exc:
                    return {**response, "message": str(exc)}
                except asyncio.CancelledError:
                    return {**response, "message": "The room closed before the request finished."}
                except Exception:
                    log.warning("Room request failed; no payload or authentication data logged.")
                    return {**response, "message": "The room request failed. Please retry."}
                finally:
                    inflight.pop(key, None)

            task = asyncio.create_task(execute())
            inflight[key] = (fingerprint, task)
        else:
            task = existing[1]
        await ws.send_json(await asyncio.shield(task))
    except ValueError as exc:
        await ws.send_json({**response, "message": str(exc)})
    except (WebSocketDisconnect, RuntimeError, OSError):
        pass


async def read_message(ws: WebSocket, max_size: int = 2048) -> dict:
    text = await ws.receive_text()
    if len(text) > max_size:
        raise ValueError("Room message is too large.")
    data = json.loads(text)
    if not isinstance(data, dict):
        raise ValueError("Invalid room message.")
    return data


@app.websocket(settings.websocket_path)
async def ws_endpoint(ws: WebSocket):
    await ws.accept()
    try:
        first = await asyncio.wait_for(read_message(ws, 20000), timeout=10)
        if first.get("type", "join") != "join":
            raise ValueError("Join the room first.")
        room, user = await authenticated_room(first.get("initData", ""), first.get("roomId"))
    except HTTPException as exc:
        code = {401: "unauthenticated", 403: "forbidden", 404: "room_not_found"}[exc.status_code]
        await ws.send_json({"type": "error", "code": code, "message": exc.detail})
        await ws.close(code=4400 + exc.status_code - 400)
        return
    except (TimeoutError, ValueError, TypeError, WebSocketDisconnect):
        with contextlib.suppress(WebSocketDisconnect, RuntimeError):
            await ws.close(code=4401)
        return

    uid = user["id"]
    conns = sockets.setdefault(room.room_id, {}).setdefault(uid, set())
    if len(conns) >= 4:
        await ws.close(code=4408)
        return
    conns.add(ws)
    room.empty_since = None
    previous = room.listeners.get(uid)
    room.listeners[uid] = {
        **user, "is_host": uid == room.host_id,
        "joined_at": previous["joined_at"] if previous else now_ms(),
    }
    try:
        pending_replies: set[asyncio.Task] = set()
        await ws.send_json({
            **room.snapshot(),
            "viewer": {**user, "can_control": await can_control(room, uid)},
        })
        await push_listeners(room)
        while rooms.rooms.get(room.room_id) is room:
            try:
                msg = await read_message(ws)
                if not limits.allow("messages", uid, 80, window=10):
                    await ws.close(code=4408)
                    break
                if "request_id" in msg:
                    if len(pending_replies) >= 8:
                        await ws.send_json({"type": "ack", "request_id": msg.get("request_id"),
                                            "ok": False, "message": "Wait for pending requests to finish."})
                    else:
                        task = asyncio.create_task(dispatch_request(ws, room, user, msg))
                        pending_replies.add(task)
                        task.add_done_callback(pending_replies.discard)
                else:
                    await handle_message(ws, room, user, msg)
            except ValueError as exc:
                await toast(ws, str(exc))
    except (WebSocketDisconnect, RuntimeError, OSError):
        pass
    finally:
        conns.discard(ws)
        if not conns:
            sockets.get(room.room_id, {}).pop(uid, None)
            room.listeners.pop(uid, None)
            if rooms.rooms.get(room.room_id) is room:
                await push_listeners(room)
        if not sockets.get(room.room_id):
            sockets.pop(room.room_id, None)


async def maintain_rooms_once():
    imports.cleanup()
    for room in list(rooms.rooms.values()):
        cur = room.current()
        if (room.status == "playing" and cur
                and room.position() > cur.duration_sec + 2):
            rooms.skip(room, playback_id=room.playback_id, natural=True)
            await push_state(room)
        if not room.listeners and room.status != "playing":
            room.empty_since = room.empty_since or now_ms()
            if now_ms() - room.empty_since > 60 * 60 * 1000:
                await close_room(room)
        else:
            room.empty_since = None


async def watchdog():
    while True:
        await asyncio.sleep(2)
        await maintain_rooms_once()


app.mount(settings.prefix + "/assets",
          StaticFiles(directory=DIST_DIR / "assets", check_dir=False), name="music-assets")


@app.get(settings.prefix + "/")
@app.get(settings.prefix + "/{path:path}")
async def room_page(path: str = ""):
    public_file = (DIST_DIR / path).resolve()
    if (public_file.is_relative_to(DIST_DIR.resolve())
            and public_file.is_file() and not any(part.startswith(".") for part in Path(path).parts)):
        return FileResponse(public_file)
    index = DIST_DIR / "index.html"
    if not index.is_file():
        return JSONResponse({"detail": "Music Room frontend has not been built."}, status_code=503)
    return FileResponse(index)
