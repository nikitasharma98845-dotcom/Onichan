"""Bounded, user-private metadata transfer jobs, independent of playback sockets."""

import asyncio
import logging
import re
import secrets
import time
import unicodedata
from dataclasses import asdict, dataclass, field, replace

from .manager import QUEUE_LIMIT, Room, Track, rooms
from .rate_limit import limits
from .spotify_provider import PAGE_SIZE, PLAYLIST_ID, SpotifyError, playlist_id, provider
from .youtube import SearchError, search_tracks

log = logging.getLogger(__name__)
ACTIVE = {"resolving", "importing", "waiting"}


@dataclass
class Preview:
    preview_id: str
    uid: int
    room_id: str
    playlist_id: str
    name: str
    snapshot: str | None
    expires_at: float
    pages: dict[int, dict] = field(default_factory=dict)
    items: dict[str, dict] = field(default_factory=dict)
    lock: asyncio.Lock = field(default_factory=asyncio.Lock, repr=False)


@dataclass
class Job:
    job_id: str
    uid: int
    room_id: str
    preview_id: str
    items: list[dict]
    expires_at: float
    kind: str = "resolve"
    status: str = "resolving"
    message: str = "Finding independent YouTube recordings. Nothing has been queued."
    retry_after: int = 0
    task: asyncio.Task | None = field(default=None, repr=False)

    def snapshot(self) -> dict:
        return {
            "job_id": self.job_id, "kind": self.kind, "status": self.status,
            "items": self.items,
            "processed": sum(item["status"] != "pending" for item in self.items),
            "total": len(self.items),
            "queued": sum(item["status"] == "queued" for item in self.items),
            "message": self.message, "retry_after": self.retry_after,
            "expires_at": int(self.expires_at * 1000),
        }


async def ensure_member(room_id: str, uid: int) -> Room:
    from . import web
    room = rooms.rooms.get(room_id)
    if room is None:
        raise SpotifyError("This room has ended. Create another with /rsong.", 404)
    try:
        member = bool(web.is_member and await web.is_member(room.chat_id, uid))
    except Exception:
        member = False
    if not member:
        raise SpotifyError("Group membership could not be confirmed. No more songs will be imported.", 403)
    # Membership may have awaited a network response while /rend ran.
    if rooms.rooms.get(room_id) is not room:
        raise SpotifyError("This room has ended. No more songs will be imported.", 404)
    return room


def normalize_item(wrapper: dict | None, index: int) -> dict:
    wrapper = wrapper if isinstance(wrapper, dict) else {}
    # /items uses item; extended-quota responses may retain the older track field.
    item = wrapper.get("item", wrapper.get("track"))
    item = item if isinstance(item, dict) else {}
    sid = item.get("id", "")
    valid_id = isinstance(sid, str) and bool(PLAYLIST_ID.fullmatch(sid))
    valid_title = isinstance(item.get("name"), str) and bool(item["name"].strip())
    title = item["name"][:300] if valid_title else "Unavailable item"
    artist_data = item.get("artists")
    artist_data = artist_data if isinstance(artist_data, list) else []
    artists = ", ".join(a["name"] for a in artist_data
                        if isinstance(a, dict) and isinstance(a.get("name"), str) and a["name"].strip())[:300]
    duration = item.get("duration_ms", 0)
    duration = int(duration / 1000) if type(duration) in (int, float) and 0 < duration <= 14400000 else 0
    reason = None
    if not item:
        reason = "This item is unavailable or has been removed."
    elif wrapper.get("is_local") or item.get("is_local"):
        reason = "Local files cannot be transferred."
    elif item.get("type") != "track":
        reason = "Only songs are supported, not episodes or other media."
    elif item.get("is_playable") is False or item.get("restrictions"):
        reason = "This recording is unavailable to the connected account."
    elif not valid_id or not valid_title or not artists or not duration:
        reason = "Not enough reliable song metadata to find a recording."
    return {
        "item_id": f"{index}:{sid if valid_id else 'unavailable'}",
        "title": title, "artists": artists, "duration_sec": duration,
        "source_url": f"https://open.spotify.com/track/{sid}" if valid_id and item.get("type") == "track" else None,
        "supported": reason is None, "reason": reason,
    }


def suggested_recording(source: dict, candidates: list[Track]) -> str | None:
    """Conservative suggestion, not a claim that the recordings are identical."""
    def tokens(text):
        clean = unicodedata.normalize("NFKD", text).lower()
        return set(re.findall(r"[^\W_]+", clean, re.UNICODE))
    title, artists = tokens(source["title"]), tokens(source["artists"])
    if not title or not artists:
        return None
    for track in candidates:
        words = tokens(track.title)
        duration_ok = abs(track.duration_sec - source["duration_sec"]) <= max(7, source["duration_sec"] * .04)
        qualifiers = {"live", "remix", "cover", "karaoke", "sped", "slowed", "nightcore", "instrumental"}
        wrong_version = bool((words & qualifiers) - (title & qualifiers))
        if duration_ok and title.issubset(words) and (artists & words) and not wrong_version:
            return track.id
    return None


class ImportService:
    def __init__(self):
        self.previews: dict[str, Preview] = {}
        self.jobs: dict[str, Job] = {}
        self.resolver_slots = asyncio.Semaphore(2)

    def cleanup(self):
        provider.cleanup()
        now = time.time()
        self.previews = {k: p for k, p in self.previews.items() if p.expires_at > now and p.room_id in rooms.rooms}
        for key, job in list(self.jobs.items()):
            if job.expires_at <= now or job.room_id not in rooms.rooms:
                if job.task:
                    job.task.cancel()
                self.jobs.pop(key, None)
        for key in list(provider.connections):
            if key[1] not in rooms.rooms:
                provider.disconnect(*key)

    async def disconnect(self, uid: int, room_id: str):
        provider.disconnect(uid, room_id)
        self.previews = {k: p for k, p in self.previews.items() if (p.uid, p.room_id) != (uid, room_id)}
        tasks = []
        for key, job in list(self.jobs.items()):
            if (job.uid, job.room_id) == (uid, room_id):
                if job.task:
                    job.task.cancel()
                    tasks.append(job.task)
                self.jobs.pop(key, None)
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)

    def owned_preview(self, preview_id: str, uid: int, room_id: str) -> Preview:
        self.cleanup()
        preview = self.previews.get(preview_id)
        if not preview or (preview.uid, preview.room_id) != (uid, room_id):
            raise SpotifyError("This private playlist preview expired or belongs to another session. Load the playlist again.", 404)
        return preview

    def owned_job(self, job_id: str, uid: int, room_id: str) -> Job:
        self.cleanup()
        job = self.jobs.get(job_id)
        if not job or (job.uid, job.room_id) != (uid, room_id):
            raise SpotifyError("This private import job expired or is unavailable to this member.", 404)
        return job

    async def preview(self, uid: int, room_id: str, link: str) -> dict:
        self.cleanup()
        pid = playlist_id(link)
        provider.require(uid, room_id)
        if len(self.previews) >= 100:
            raise SpotifyError("Playlist previews are busy. Try again later.", 429, 60)
        if not limits.allow("spotify_preview", uid, 5):
            raise SpotifyError("You can open five playlist previews per minute.", 429, 60)
        data = await provider.api(uid, room_id, f"/playlists/{pid}", {"fields": "name,snapshot_id"})
        own = [p for p in self.previews.values() if (p.uid, p.room_id) == (uid, room_id)]
        for old in sorted(own, key=lambda p: p.expires_at)[:-1]:
            self.previews.pop(old.preview_id, None)
        p = Preview("p" + secrets.token_urlsafe(16), uid, room_id, pid,
                    str(data.get("name") or "Spotify playlist")[:300],
                    data.get("snapshot_id"), time.time() + 1800)
        self.previews[p.preview_id] = p
        try:
            return await self.page(p, 0)
        except BaseException:
            self.previews.pop(p.preview_id, None)
            raise

    async def page(self, p: Preview, offset: int) -> dict:
        provider.require(p.uid, p.room_id)
        if type(offset) is not int or offset < 0 or offset > 10000 or offset % PAGE_SIZE:
            raise SpotifyError("Choose a valid playlist page.")
        async with p.lock:
            if offset in p.pages:
                return p.pages[offset]
            if offset and not any(page["next_offset"] == offset for page in p.pages.values()):
                raise SpotifyError("Load the preceding playlist page first.")
            if not limits.allow("spotify_page", p.uid, 30):
                raise SpotifyError("Too many playlist pages. Wait a minute.", 429, 60)
            if offset and p.snapshot:
                meta = await provider.api(p.uid, p.room_id, f"/playlists/{p.playlist_id}", {"fields": "snapshot_id"})
                if meta.get("snapshot_id") != p.snapshot:
                    raise SpotifyError("This playlist changed while you were previewing it. Load a fresh preview before continuing.", 409)
            data = await provider.api(p.uid, p.room_id, f"/playlists/{p.playlist_id}/items",
                                      {"limit": PAGE_SIZE, "offset": offset})
            entries, total = data.get("items"), data.get("total")
            if not isinstance(entries, list) or type(total) is not int or total < 0:
                raise SpotifyError("Spotify returned an incomplete playlist page. Please retry.", 502)
            if total > 10000 or len(entries) > PAGE_SIZE:
                raise SpotifyError("This playlist exceeds the 10,000-item preview safety limit. Split it into smaller playlists; nothing was truncated.", 413)
            if offset < total and not entries:
                raise SpotifyError("Spotify returned an empty page before the playlist ended. Retry or reload the preview.", 502)
            items = [normalize_item(item, offset + i) for i, item in enumerate(entries)]
            if sum(len(p.items) for p in self.previews.values()) + len(items) > 25000:
                raise SpotifyError("Playlist preview storage is busy. Disconnect an old preview or try again after it expires; nothing was truncated.", 429, 60)
            next_offset = offset + PAGE_SIZE if offset + len(entries) < total else None
            if next_offset is not None and len(entries) != PAGE_SIZE:
                raise SpotifyError("Spotify returned a partial page. Reload the preview to avoid missing songs.", 502)
            response = {
                "preview_id": p.preview_id, "name": p.name,
                "source_url": f"https://open.spotify.com/playlist/{p.playlist_id}",
                "total": total, "items": items, "offset": offset,
                "next_offset": next_offset, "expires_at": int(p.expires_at * 1000),
            }
            p.pages[offset] = response
            p.items.update({item["item_id"]: item for item in items})
            return response

    def active(self, uid: int, room_id: str) -> Job | None:
        return next((j for j in reversed(list(self.jobs.values()))
                     if (j.uid, j.room_id) == (uid, room_id) and j.status in ACTIVE), None)

    def spawn(self, job: Job, run):
        async def wrapper():
            try:
                await run()
            except asyncio.CancelledError:
                job.status, job.message = "cancelled", "Cancelled. Songs already queued remain in the room."
            except SpotifyError as exc:
                job.status = "partial" if any(i["status"] == "queued" for i in job.items) else "error"
                job.message, job.retry_after = str(exc), exc.retry_after
            except Exception:
                # Do not log response bodies, tokens, playlist data or signed identity.
                log.warning("Music import worker failed; member received a retryable error.")
                job.status, job.message = "error", "Import work failed. Retry the remaining items; queued songs will not be duplicated."
            finally:
                job.retry_after = 0 if job.status not in ACTIVE else job.retry_after
                job.task = None
        job.task = asyncio.create_task(wrapper())

    def resolve(self, p: Preview, item_ids: list[str], user: dict) -> Job:
        provider.require(p.uid, p.room_id)
        if not item_ids or len(item_ids) > 50 or len(set(item_ids)) != len(item_ids):
            raise SpotifyError("Choose one to fifty distinct playlist entries per batch.")
        sources = [p.items.get(i) for i in item_ids]
        if any(not item or not item["supported"] for item in sources):
            raise SpotifyError("Choose supported songs from your loaded private preview.")
        active = self.active(p.uid, p.room_id)
        if active:
            if active.kind == "resolve" and active.preview_id == p.preview_id and [i["source"]["item_id"] for i in active.items] == item_ids:
                return active
            raise SpotifyError("Finish or cancel your current import before starting another.", 409)
        if len([j for j in self.jobs.values() if j.status in ACTIVE]) >= 20 or len(self.jobs) >= 200:
            raise SpotifyError("Playlist matching is busy. Try again shortly.", 429, 60)
        if not limits.allow("spotify_resolve", p.uid, 5):
            raise SpotifyError("Too many matching jobs. Wait a minute before retrying.", 429, 60)
        own = [j for j in self.jobs.values() if (j.uid, j.room_id) == (p.uid, p.room_id)]
        for old in sorted(own, key=lambda j: j.expires_at)[:-1]:
            self.jobs.pop(old.job_id, None)
        job = Job("j" + secrets.token_urlsafe(16), p.uid, p.room_id, p.preview_id, [
            {"source": dict(item), "candidates": [], "suggested_id": None,
             "status": "pending", "message": "Waiting for matching.", "entry_id": None}
            for item in sources
        ], time.time() + 3600)
        self.jobs[job.job_id] = job
        self.spawn(job, lambda: self.run_resolve(job, user))
        return job

    async def wait_limit(self, job: Job, scope: str, limit: int):
        while True:
            provider.require(job.uid, job.room_id)
            if time.time() >= job.expires_at:
                raise SpotifyError("This import session expired. Start a fresh preview.", 401)
            if limits.allow(scope, job.uid, limit):
                job.status = "resolving" if job.kind == "resolve" else "importing"
                job.retry_after = 0
                return
            wait = limits.retry_after(scope, job.uid, limit)
            job.status, job.retry_after = "waiting", wait
            job.message = f"Waiting for the shared {'10 searches' if scope == 'search' else '3 additions'}/minute member limit. Cancel any time."
            await asyncio.sleep(min(max(wait, .1), 1))

    async def run_resolve(self, job: Job, user: dict):
        async with self.resolver_slots:
            for item in job.items:
                await ensure_member(job.room_id, job.uid)
                await self.wait_limit(job, "search", 10)
                job.message = "Finding YouTube recordings. Review every selected match before sharing."
                source = item["source"]
                query = f"{source['artists']} {source['title']}"[:200]
                try:
                    candidates = await search_tracks(query, user["first_name"])
                    item["candidates"] = [asdict(t) for t in candidates]
                    item["suggested_id"] = suggested_recording(source, candidates)
                    item["status"] = "ready" if candidates else "unavailable"
                    item["message"] = ("Suggested recording — check the title, artist and duration."
                                       if item["suggested_id"] else
                                       "No certain match. Choose a recording explicitly." if candidates
                                       else "No playable YouTube recordings found. Nothing will be queued.")
                except (SearchError, ValueError) as exc:
                    item["status"], item["message"] = "unavailable", str(exc)
                await asyncio.sleep(.25)
        job.status = "ready"
        job.message = "Matching finished. Only recordings you select and confirm will be shared."

    def start_import(self, job: Job, choices: list[dict], user: dict) -> Job:
        provider.require(job.uid, job.room_id)
        if job.status in ACTIVE:
            if job.kind == "import":
                return job  # An HTTP retry observes the existing job, not another worker.
            raise SpotifyError("Matching has not finished. Wait or cancel it first.", 409)
        if not choices or len(choices) > 50 or len({c["item_id"] for c in choices}) != len(choices):
            raise SpotifyError("Choose one to fifty distinct recordings.")
        selected = []
        for choice in choices:
            item = next((i for i in job.items if i["source"]["item_id"] == choice["item_id"]), None)
            if item is None or not any(c["id"] == choice["video_id"] for c in item["candidates"]):
                raise SpotifyError("Choose a recording from this job's reviewed YouTube candidates.")
            if item["status"] != "queued":
                selected.append((item, choice["video_id"]))
        if not selected:
            job.status, job.message = "completed", "These selected entries were already queued. No duplicates were added."
            return job
        job.kind, job.status = "import", "importing"
        job.message = "Adding reviewed recordings within the existing queue and member limits."
        self.spawn(job, lambda: self.run_import(job, selected, user))
        return job

    async def run_import(self, job: Job, selected: list[tuple[dict, str]], user: dict):
        from .web import push_state
        for item, video_id in selected:
            room = await ensure_member(job.room_id, job.uid)
            if len(room.queue) - room.index >= QUEUE_LIMIT:
                item["status"], item["message"] = "failed", "Queue full. Retry after songs finish or the host removes upcoming entries."
                continue
            await self.wait_limit(job, "add", 3)
            room = await ensure_member(job.room_id, job.uid)
            provider.require(job.uid, job.room_id)
            # No await between membership/capacity validation, commit and receipt.
            candidate = next(c for c in item["candidates"] if c["id"] == video_id)
            chosen = Track(**candidate)
            chosen = replace(chosen, added_by=user["first_name"],
                             source_name="Spotify", source_url=item["source"]["source_url"])
            try:
                position = rooms.add(room, chosen)
            except ValueError as exc:
                item["status"], item["message"] = "failed", str(exc)
                continue
            item["entry_id"] = room.queue[room.index + position].entry_id
            item["status"], item["message"] = "queued", "Confirmed in the shared queue."
            job.message = "Adding reviewed recordings. Already queued entries are safe to retry."
            await push_state(room)
        failed = any(item["status"] != "queued" for item, _ in selected)
        job.status = "partial" if failed else "completed"
        job.message = ("Some selected entries were not added. Retry failed entries after making queue space."
                       if failed else "Selected recordings were queued. Spotify audio was not transferred.")

    async def cancel(self, job: Job):
        if job.task:
            task = job.task
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        job.status, job.retry_after = "cancelled", 0
        job.message = "Cancelled. Already queued recordings remain; retry only the remaining choices."


imports = ImportService()
