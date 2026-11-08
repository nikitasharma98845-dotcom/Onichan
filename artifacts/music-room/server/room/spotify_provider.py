"""Spotify personal playlist metadata only. OAuth credentials never leave RAM."""

import asyncio
import base64
import hashlib
import math
import re
import secrets
import time
from dataclasses import dataclass, field
from urllib.parse import urlencode, urlsplit

import httpx

from .config import settings

PLAYLIST_ID = re.compile(r"[A-Za-z0-9]{22}")
SCOPE = "playlist-read-private playlist-read-collaborative"
PAGE_SIZE = 50


class SpotifyError(Exception):
    def __init__(self, message: str, status: int = 400, retry_after: int = 0):
        super().__init__(message)
        self.status = status
        self.retry_after = retry_after


def playlist_id(value: str) -> str:
    """Parse data, never fetch or redirect through a user-provided URL."""
    if value.startswith("spotify:playlist:"):
        candidate = value.removeprefix("spotify:playlist:")
    else:
        try:
            url = urlsplit(value)
            if (url.scheme != "https" or url.hostname != "open.spotify.com"
                    or url.username or url.password or url.port not in (None, 443)
                    or url.fragment):
                raise ValueError()
            parts = url.path.strip("/").split("/")
            if parts and re.fullmatch(r"intl-[a-z]{2}", parts[0]):
                parts.pop(0)
            if len(parts) != 2 or parts[0] != "playlist":
                raise ValueError()
            candidate = parts[1]
        except ValueError:
            raise SpotifyError("Use an https://open.spotify.com/playlist/… link, not a short link, album or library.") from None
    if not PLAYLIST_ID.fullmatch(candidate):
        raise SpotifyError("That Spotify playlist link is invalid.")
    return candidate


@dataclass
class Connection:
    token: str = field(repr=False)
    expires_at: float


@dataclass
class Flow:
    uid: int
    room_id: str
    verifier: str = field(repr=False)
    state: str = field(repr=False)
    browser_proof: str = field(repr=False)
    expires_at: float


class SpotifyProvider:
    def __init__(self):
        self.connections: dict[tuple[int, str], Connection] = {}
        self.tickets: dict[str, Flow] = {}
        self.flows: dict[str, Flow] = {}
        self.messages: dict[tuple[int, str], str] = {}
        self.retry_until = 0.0
        self.slots = asyncio.Semaphore(4)

    def cleanup(self):
        now = time.time()
        self.connections = {key: c for key, c in self.connections.items() if c.expires_at > now}
        self.tickets = {key: f for key, f in self.tickets.items() if f.expires_at > now}
        self.flows = {key: f for key, f in self.flows.items() if f.expires_at > now}
        if len(self.messages) > 256:
            self.messages.clear()

    def disconnect(self, uid: int, room_id: str):
        key = (uid, room_id)
        self.connections.pop(key, None)
        self.messages.pop(key, None)
        self.tickets = {k: f for k, f in self.tickets.items() if (f.uid, f.room_id) != key}
        self.flows = {k: f for k, f in self.flows.items() if (f.uid, f.room_id) != key}

    def require(self, uid: int, room_id: str) -> Connection:
        self.cleanup()
        connection = self.connections.get((uid, room_id))
        if connection is None:
            raise SpotifyError("Spotify authorization is missing or expired. Connect your Spotify account again.", 401)
        return connection

    def begin(self, uid: int, room_id: str) -> str:
        self.cleanup()
        if error := settings.spotify_setup_error():
            raise SpotifyError(error, 503)
        if len(self.flows) + len(self.tickets) >= 256:
            raise SpotifyError("Spotify authorization is busy. Try again shortly.", 429, 30)
        if (uid, room_id) not in self.connections and len(self.connections) >= 512:
            raise SpotifyError("Spotify connections are busy. Try again after an existing session expires.", 429, 60)
        # An external browser first visits our one-time launch route. It sets
        # the cookie in THAT browser, so Telegram webview cookie isolation works.
        self.disconnect_pending(uid, room_id)
        flow = Flow(uid, room_id, secrets.token_urlsafe(64), secrets.token_urlsafe(32),
                    secrets.token_urlsafe(32), time.time() + 600)
        ticket = secrets.token_urlsafe(32)
        self.tickets[ticket] = flow
        origin = settings.spotify_callback_url().removesuffix("/callback")
        return origin + "/authorize?" + urlencode({"ticket": ticket})

    def disconnect_pending(self, uid: int, room_id: str):
        key = (uid, room_id)
        self.messages.pop(key, None)
        self.tickets = {k: f for k, f in self.tickets.items() if (f.uid, f.room_id) != key}
        self.flows = {k: f for k, f in self.flows.items() if (f.uid, f.room_id) != key}

    def launch(self, ticket: str) -> tuple[Flow, str]:
        self.cleanup()
        flow = self.tickets.pop(ticket, None)
        if not flow:
            raise SpotifyError("This connection link has expired or was already used. Connect again in the room.", 400)
        challenge = base64.urlsafe_b64encode(hashlib.sha256(flow.verifier.encode()).digest()).decode().rstrip("=")
        self.flows[flow.state] = flow
        return flow, "https://accounts.spotify.com/authorize?" + urlencode({
            "client_id": settings.spotify_client_id, "response_type": "code",
            "redirect_uri": settings.spotify_callback_url(), "state": flow.state,
            "code_challenge_method": "S256", "code_challenge": challenge,
            "scope": SCOPE,
        })

    async def finish(self, state: str, proof: str, code: str | None, error: str | None) -> Flow:
        self.cleanup()
        flow = self.flows.get(state)
        if not flow or not proof or not secrets.compare_digest(flow.browser_proof, proof):
            raise SpotifyError("The authorization session is missing, expired or from another browser. Connect again.", 400)
        # Consume state before an await; the code/cookie cannot be replayed.
        self.flows.pop(state)
        key = (flow.uid, flow.room_id)
        if error or not code or len(code) > 2048:
            self.messages[key] = "Spotify access was denied. No playlist was imported."
            raise SpotifyError(self.messages[key], 403)
        try:
            data = await self.http("POST", "https://accounts.spotify.com/api/token", data={
                "client_id": settings.spotify_client_id, "grant_type": "authorization_code",
                "code": code, "code_verifier": flow.verifier,
                "redirect_uri": settings.spotify_callback_url(),
            })
            token, lifetime = data.get("access_token"), data.get("expires_in")
            scope = set(str(data.get("scope", "")).split())
            if (not isinstance(token, str) or not token or type(lifetime) not in (int, float)
                    or not math.isfinite(lifetime) or lifetime <= 0):
                raise SpotifyError("Spotify returned an invalid authorization response.", 502)
            if not set(SCOPE.split()).issubset(scope):
                raise SpotifyError("Spotify did not grant playlist-read permission. Reconnect and allow playlist access.", 403)
            self.connections[key] = Connection(token, time.time() + max(1, min(3600, lifetime)))
            self.messages.pop(key, None)
        except SpotifyError as exc:
            self.messages[key] = str(exc)
            raise
        return flow

    async def http(self, method: str, url: str, **kwargs) -> dict:
        wait = math.ceil(self.retry_until - time.monotonic())
        if wait > 0:
            raise SpotifyError("Spotify is rate-limiting this app. Please wait before retrying.", 429, wait)
        try:
            async with self.slots:
                async with httpx.AsyncClient(timeout=18, follow_redirects=False) as client:
                    response = await client.request(method, url, **kwargs)
        except (httpx.HTTPError, OSError):
            raise SpotifyError("Spotify could not be reached. Please try again.", 503) from None
        if response.status_code == 429:
            try:
                wait = max(1, min(3600, int(response.headers.get("Retry-After", "60"))))
            except ValueError:
                wait = 60
            self.retry_until = time.monotonic() + wait
            raise SpotifyError("Spotify is rate-limiting this app. Please wait before retrying.", 429, wait)
        if response.status_code == 401:
            raise SpotifyError("Spotify authorization expired or was revoked. Reconnect your account.", 401)
        if response.status_code == 403:
            raise SpotifyError(
                "Spotify denied access. Use a playlist you own or collaborate on, ensure your account is authorized for this developer app, and check the app owner's Premium/quota access.", 403)
        if response.status_code == 404:
            raise SpotifyError("This playlist is unavailable to your Spotify account.", 404)
        if response.status_code >= 400 or 300 <= response.status_code < 400:
            raise SpotifyError("Spotify rejected this request. Check app setup and reconnect if needed.", 502)
        try:
            data = response.json()
            if not isinstance(data, dict):
                raise ValueError()
            return data
        except (ValueError, TypeError):
            raise SpotifyError("Spotify returned an unreadable response. Please retry.", 502) from None

    async def api(self, uid: int, room_id: str, path: str, params: dict | None = None) -> dict:
        connection = self.require(uid, room_id)
        try:
            return await self.http("GET", "https://api.spotify.com/v1" + path,
                                   headers={"Authorization": "Bearer " + connection.token},
                                   params=params)
        except SpotifyError as exc:
            if exc.status == 401:
                self.connections.pop((uid, room_id), None)
            raise


provider = SpotifyProvider()
