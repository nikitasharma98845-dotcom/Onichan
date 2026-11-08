"""Authenticated playlist transfer endpoints and public, state-protected OAuth."""

import secrets
from html import escape

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from pydantic import BaseModel, ConfigDict, Field, StrictBool

from .config import settings
from .spotify_imports import ensure_member, imports
from .spotify_provider import SpotifyError, provider

router = APIRouter(prefix="/api/music-room/spotify")
COOKIE = "mr_spotify_link"
COOKIE_PATH = "/api/music-room/spotify"


class Identity(BaseModel):
    model_config = ConfigDict(extra="forbid")
    init_data: str = Field(alias="initData", min_length=1, max_length=16384)
    room_id: str = Field(alias="roomId", pattern=r"^[A-Za-z0-9_-]{1,64}$")


class PreviewInput(Identity):
    playlist_url: str = Field(min_length=1, max_length=500)
    consent: StrictBool


class PageInput(Identity):
    preview_id: str = Field(min_length=1, max_length=64)
    offset: int = Field(ge=0, le=10000, strict=True)


class ResolveInput(Identity):
    preview_id: str = Field(min_length=1, max_length=64)
    item_ids: list[str] = Field(min_length=1, max_length=50)


class JobInput(Identity):
    job_id: str = Field(min_length=1, max_length=64)


class Selection(BaseModel):
    model_config = ConfigDict(extra="forbid")
    item_id: str = Field(min_length=1, max_length=64)
    video_id: str = Field(pattern=r"^[A-Za-z0-9_-]{11}$")


class ImportInput(JobInput):
    selections: list[Selection] = Field(min_length=1, max_length=50)
    consent: StrictBool


async def identity(body: Identity):
    from .web import authenticated_room
    return await authenticated_room(body.init_data, body.room_id)


def status(uid: int, room_id: str) -> dict:
    imports.cleanup()
    connection = provider.connections.get((uid, room_id))
    error = settings.spotify_setup_error()
    try:
        callback = settings.spotify_callback_url()
    except ValueError:
        callback = None
    own = [j for j in imports.jobs.values() if (j.uid, j.room_id) == (uid, room_id)]
    return {
        "configured": error is None, "connected": bool(connection),
        "expires_at": int(connection.expires_at * 1000) if connection else None,
        "callback_url": callback,
        "message": (error or provider.messages.get((uid, room_id))
                    or ("Connected for personal playlist metadata transfer only."
                        if connection else "Connect your Spotify account to read a playlist you own or collaborate on.")),
        "quota_mode": settings.spotify_quota_mode if settings.spotify_quota_mode in ("development", "extended") else "unverified",
        "active_job_id": own[-1].job_id if own else None,
    }


@router.post("/status")
async def connection_status(body: Identity):
    room, user = await identity(body)
    return status(user["id"], room.room_id)


@router.post("/connect")
async def connect(body: Identity):
    room, user = await identity(body)
    from .rate_limit import limits
    if not limits.allow("spotify_connect", user["id"], 5):
        raise SpotifyError("Too many connection attempts. Wait a minute.", 429, 60)
    return {"authorize_url": provider.begin(user["id"], room.room_id)}


@router.post("/disconnect")
async def disconnect(body: Identity):
    room, user = await identity(body)
    await imports.disconnect(user["id"], room.room_id)
    return status(user["id"], room.room_id)


@router.get("/authorize")
async def authorize(ticket: str = Query(min_length=40, max_length=64)):
    flow, url = provider.launch(ticket)
    await ensure_member(flow.room_id, flow.uid)
    response = RedirectResponse(url, status_code=303)
    response.set_cookie(COOKIE, flow.browser_proof, max_age=600, httponly=True,
                        secure=True, samesite="lax", path=COOKIE_PATH)
    response.headers["Referrer-Policy"] = "no-referrer"
    return response


@router.get("/callback")
async def callback(request: Request, state: str = Query(default="", max_length=128),
                   code: str | None = Query(default=None, max_length=2048),
                   error: str | None = Query(default=None, max_length=128)):
    provider.cleanup()
    flow = provider.flows.get(state)
    proof = request.cookies.get(COOKIE, "")
    ok = False
    verified = False
    try:
        if not flow or not proof or not secrets.compare_digest(flow.browser_proof, proof):
            raise SpotifyError("Invalid or expired Spotify authorization. Connect again in your room.")
        verified = True
        await ensure_member(flow.room_id, flow.uid)
        await provider.finish(state, proof, code, error)
        await ensure_member(flow.room_id, flow.uid)
        ok = True
    except SpotifyError as exc:
        if flow and verified:
            provider.connections.pop((flow.uid, flow.room_id), None)
            provider.messages[(flow.uid, flow.room_id)] = str(exc)
            provider.flows.pop(state, None)
    # Strip the one-use authorization code/state from the address before HTML.
    response = RedirectResponse(COOKIE_PATH + "/result?ok=" + ("1" if ok else "0"), status_code=303)
    response.delete_cookie(COOKIE, path=COOKIE_PATH, secure=True, httponly=True, samesite="lax")
    response.headers["Referrer-Policy"] = "no-referrer"
    return response


@router.get("/result", response_class=HTMLResponse)
async def result(ok: str = "0"):
    title = "Spotify connected" if ok == "1" else "Spotify connection not completed"
    detail = ("Return to your open Music Room and refresh the connection. "
              "No songs are shared until you review recordings and confirm."
              if ok == "1" else
              "Return to Music Room, refresh the connection to see the reason, then try Connect again. "
              "Use the same browser for Spotify sign-in and its return page.")
    return HTMLResponse(
        "<!doctype html><html lang='en'><meta charset='utf-8'>"
        "<meta name='viewport' content='width=device-width,initial-scale=1'>"
        f"<title>{title}</title><style>body{{margin:0;background:#fff4fa;color:#29152d;"
        "font:17px system-ui;min-height:100vh;display:grid;place-items:center}}"
        "main{max-width:34rem;margin:1.5rem;padding:2rem;border:2px solid;"
        "border-radius:1.5rem;background:#fff;box-shadow:5px 5px #d92f83}h1{font-size:1.8rem}"
        "p{line-height:1.7}</style>"
        f"<main><h1>{escape(title)}</h1><p>{escape(detail)}</p>"
        "<p>You can now close this browser tab.</p></main></html>",
        headers={"Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; frame-ancestors 'none'",
                 "Referrer-Policy": "no-referrer"},
    )


@router.post("/preview")
async def preview(body: PreviewInput):
    room, user = await identity(body)
    if not body.consent:
        raise SpotifyError("Confirm personal playlist metadata transfer before loading a preview.")
    return await imports.preview(user["id"], room.room_id, body.playlist_url.strip())


@router.post("/page")
async def page(body: PageInput):
    room, user = await identity(body)
    p = imports.owned_preview(body.preview_id, user["id"], room.room_id)
    return await imports.page(p, body.offset)


@router.post("/resolve")
async def resolve(body: ResolveInput):
    room, user = await identity(body)
    p = imports.owned_preview(body.preview_id, user["id"], room.room_id)
    return imports.resolve(p, body.item_ids, user).snapshot()


@router.post("/job")
async def job(body: JobInput):
    room, user = await identity(body)
    return imports.owned_job(body.job_id, user["id"], room.room_id).snapshot()


@router.post("/cancel")
async def cancel(body: JobInput):
    room, user = await identity(body)
    j = imports.owned_job(body.job_id, user["id"], room.room_id)
    await imports.cancel(j)
    return j.snapshot()


@router.post("/import")
async def commit(body: ImportInput):
    room, user = await identity(body)
    if not body.consent:
        raise SpotifyError("Confirm sharing your selected song information in this room before importing.")
    j = imports.owned_job(body.job_id, user["id"], room.room_id)
    return imports.start_import(j, [s.model_dump() for s in body.selections], user).snapshot()
