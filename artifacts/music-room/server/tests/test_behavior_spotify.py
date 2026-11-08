"""Synthetic OAuth, provider responses and job tests. No real Spotify account."""

import asyncio
import time
from dataclasses import asdict
from unittest.mock import AsyncMock, patch
from urllib.parse import parse_qs, urlsplit

import httpx

from helpers import RoomCase, signed, track
from room import spotify_imports as si, spotify_provider as sp, web
from room.config import settings
from room.manager import rooms
from room.rate_limit import limits
from room.spotify_routes import status

PID = "AbCdEfGhIjKlMnOpQrStUv"
SID = "1234567890123456789012"
ACCESS = "SYNTHETIC_SPOTIFY_TOKEN_NOT_A_CREDENTIAL"


def song(name="Test Song", sid=SID, **extra):
    return {"item": {"id": sid, "type": "track", "name": name,
                     "artists": [{"name": "Test Artist"}], "duration_ms": 200000, **extra}}


class SpotifyTransfer(RoomCase):
    async def asyncSetUp(self):
        sp.provider.connections.clear()
        sp.provider.tickets.clear()
        sp.provider.flows.clear()
        sp.provider.messages.clear()
        sp.provider.retry_until = 0
        si.imports.jobs.clear()
        si.imports.previews.clear()
        self.room_obj = self.room()
        self.key = (7, self.room_obj.room_id)
        sp.provider.connections[self.key] = sp.Connection(ACCESS, time.time() + 3600)
        self.client_id_patch = patch.object(settings, "spotify_client_id", "a" * 32)
        self.client_id_patch.start()
        self.patchers.append(self.client_id_patch)
        self.user = {"id": 7, "first_name": "Test Listener"}

    async def asyncTearDown(self):
        tasks = [job.task for job in si.imports.jobs.values() if job.task]
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        si.imports.jobs.clear()
        si.imports.previews.clear()
        sp.provider.connections.clear()
        sp.provider.tickets.clear()
        sp.provider.flows.clear()
        sp.provider.messages.clear()

    async def preview(self, count=2):
        async def api(_uid, _room, path, params=None):
            if path.endswith("/items"):
                return {"items": [song(f"Song {i}") for i in range(count)], "total": count}
            return {"name": "Personal playlist", "snapshot_id": "snapshot"}
        with patch.object(sp.provider, "api", AsyncMock(side_effect=api)):
            result = await si.imports.preview(7, self.room_obj.room_id, f"https://open.spotify.com/playlist/{PID}")
        return si.imports.owned_preview(result["preview_id"], *self.key)

    async def resolved(self, count=2):
        preview = await self.preview(count)
        with patch.object(si, "search_tracks", AsyncMock(return_value=[track(title="Test Artist Test Song")])):
            job = si.imports.resolve(preview, list(preview.items), self.user)
            await job.task
        self.assertEqual(job.status, "ready")
        return job

    def choices(self, job):
        return [{"item_id": i["source"]["item_id"], "video_id": i["candidates"][0]["id"]} for i in job.items]

    async def test_playlist_links_are_strict_data_not_arbitrary_fetch_targets(self):
        for link in (f"https://open.spotify.com/playlist/{PID}?si=abc",
                     f"https://open.spotify.com/intl-en/playlist/{PID}",
                     f"spotify:playlist:{PID}"):
            self.assertEqual(sp.playlist_id(link), PID)
        for link in ("http://127.0.0.1/private", f"https://open.spotify.com.evil.test/playlist/{PID}",
                     f"https://user:pass@open.spotify.com/playlist/{PID}",
                     f"https://open.spotify.com:8443/playlist/{PID}",
                     f"https://open.spotify.com/album/{PID}", "https://spotify.link/short",
                     "file:///etc/passwd", f"https://open.spotify.com/playlist/{PID}/extra"):
            with self.subTest(link=link), self.assertRaises(sp.SpotifyError):
                sp.playlist_id(link)

    async def test_status_and_oauth_never_return_tokens_and_bind_user_room_pkce_cookie(self):
        self.assertNotIn(ACCESS, str(status(*self.key)))
        launch = sp.provider.begin(*self.key)
        ticket = parse_qs(urlsplit(launch).query)["ticket"][0]
        flow, authorization = sp.provider.launch(ticket)
        params = parse_qs(urlsplit(authorization).query)
        self.assertEqual(params["code_challenge_method"], ["S256"])
        self.assertNotIn(flow.verifier, authorization)
        self.assertNotIn(ACCESS, launch + authorization)
        with self.assertRaises(sp.SpotifyError):
            sp.provider.launch(ticket)
        with patch.object(sp.provider, "http", AsyncMock(return_value={
            "access_token": ACCESS, "expires_in": 3600, "scope": sp.SCOPE,
        })) as exchange:
            with self.assertRaises(sp.SpotifyError):
                await sp.provider.finish(flow.state, "wrong-browser", "code", None)
            exchange.assert_not_awaited()
            await sp.provider.finish(flow.state, flow.browser_proof, "code", None)
            payload = exchange.call_args.kwargs["data"]
            self.assertEqual(payload["code_verifier"], flow.verifier)
            self.assertEqual(payload["client_id"], "a" * 32)
            self.assertEqual(set(sp.provider.connections), {self.key})
            with self.assertRaises(sp.SpotifyError):
                await sp.provider.finish(flow.state, flow.browser_proof, "code", None)
        self.assertNotIn(ACCESS, repr(sp.provider.connections[self.key]))
        self.assertNotIn(ACCESS, str(status(*self.key)))
        self.assertFalse(status(9, self.room_obj.room_id)["connected"])

    async def test_missing_configuration_denial_and_expiry_are_explicit(self):
        with patch.object(settings, "spotify_client_id", ""):
            self.assertFalse(status(*self.key)["configured"])
            with self.assertRaises(sp.SpotifyError) as error:
                sp.provider.begin(*self.key)
            self.assertEqual(error.exception.status, 503)
        link = sp.provider.begin(*self.key)
        flow, _ = sp.provider.launch(parse_qs(urlsplit(link).query)["ticket"][0])
        with self.assertRaises(sp.SpotifyError):
            await sp.provider.finish(flow.state, flow.browser_proof, None, "access_denied")
        self.assertIn("denied", sp.provider.messages[self.key])
        sp.provider.connections[self.key].expires_at = time.time() - 1
        self.assertFalse(status(*self.key)["connected"])
        with self.assertRaises(sp.SpotifyError) as error:
            sp.provider.require(*self.key)
        self.assertEqual(error.exception.status, 401)

    async def test_http_routes_require_signed_membership_and_explicit_consent(self):
        body = {"initData": signed(room_id=self.room_obj.room_id), "roomId": self.room_obj.room_id}
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=web.app), base_url="https://test") as c:
            r = await c.post("/api/music-room/spotify/status", json={**body, "initData": "unsigned"})
            self.assertEqual(r.status_code, 401)
            with patch.object(sp.provider, "api", AsyncMock()) as api:
                r = await c.post("/api/music-room/spotify/preview", json={
                    **body, "playlist_url": f"https://open.spotify.com/playlist/{PID}", "consent": False})
                self.assertEqual(r.status_code, 400)
                api.assert_not_awaited()
            web.is_member.return_value = False
            for endpoint in ("status", "connect", "disconnect"):
                r = await c.post("/api/music-room/spotify/" + endpoint, json=body)
                self.assertEqual(r.status_code, 403)

    async def test_oauth_browser_cookie_and_code_stripping_routes(self):
        body = {"initData": signed(room_id=self.room_obj.room_id), "roomId": self.room_obj.room_id}
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=web.app), base_url="https://music.example") as c:
            launch = await c.post("/api/music-room/spotify/connect", json=body)
            self.assertEqual(launch.status_code, 200)
            self.assertNotIn(ACCESS, launch.text)
            authorize = await c.get(launch.json()["authorize_url"])
            self.assertEqual(authorize.status_code, 303)
            cookie = authorize.headers["set-cookie"]
            for flag in ("HttpOnly", "Secure", "SameSite=lax"):
                self.assertIn(flag, cookie)
            state = parse_qs(urlsplit(authorize.headers["location"]).query)["state"][0]
            with patch.object(sp.provider, "http", AsyncMock(return_value={
                "access_token": ACCESS, "expires_in": 3600, "scope": sp.SCOPE,
            })):
                callback = await c.get("/api/music-room/spotify/callback", params={"code": "synthetic-code", "state": state})
            self.assertEqual(callback.status_code, 303)
            self.assertEqual(callback.headers["location"], "/api/music-room/spotify/result?ok=1")
            self.assertNotIn(state, callback.text + callback.headers["location"])
            self.assertNotIn(ACCESS, callback.text + str(callback.headers))
            page = await c.get(callback.headers["location"])
            self.assertIn("Spotify connected", page.text)
            self.assertIn("frame-ancestors 'none'", page.headers["content-security-policy"])
            replay = await c.get("/api/music-room/spotify/callback", params={"code": "synthetic-code", "state": state})
            self.assertIn("ok=0", replay.headers["location"])

    async def test_pagination_handles_every_page_and_ignores_provider_next_url(self):
        calls = []
        async def api(_uid, _room, path, params=None):
            calls.append((path, params))
            if path.endswith("/items"):
                offset = params["offset"]
                return {"total": 51, "items": [song()] * (50 if offset == 0 else 1),
                        "next": "http://127.0.0.1/do-not-fetch"}
            return {"name": "51 songs", "snapshot_id": "stable"}
        with patch.object(sp.provider, "api", AsyncMock(side_effect=api)):
            first = await si.imports.preview(*self.key, f"https://open.spotify.com/playlist/{PID}")
            p = si.imports.owned_preview(first["preview_id"], *self.key)
            last = await si.imports.page(p, 50)
            self.assertEqual(first["next_offset"], 50)
            self.assertIsNone(last["next_offset"])
            self.assertEqual(len(p.items), 51)
            self.assertNotEqual(first["items"][0]["item_id"], first["items"][1]["item_id"])
            self.assertEqual(len({item["source_url"] for item in p.items.values()}), 1)
            self.assertEqual(await si.imports.page(p, 50), last)  # idempotent page reload
            self.assertTrue(all(path.startswith(f"/playlists/{PID}") for path, _ in calls))

    async def test_null_local_episode_restricted_and_malformed_items_are_visible_not_matched(self):
        wrappers = [None, {"item": None}, song(is_local=True), song(type="episode"),
                    song(is_playable=False), song(artists=None), song(name=None)]
        for i, wrapper in enumerate(wrappers):
            result = si.normalize_item(wrapper, i)
            self.assertFalse(result["supported"])
            self.assertTrue(result["reason"])
        self.assertTrue(si.normalize_item(song(), 0)["supported"])

    async def test_playlist_change_and_incomplete_pages_are_not_silently_truncated(self):
        p = await self.preview(1)
        p.pages[0]["next_offset"] = 50
        with patch.object(sp.provider, "api", AsyncMock(return_value={"snapshot_id": "changed"})):
            with self.assertRaises(sp.SpotifyError) as error:
                await si.imports.page(p, 50)
            self.assertEqual(error.exception.status, 409)
        p.snapshot = None
        for data in ({"items": [], "total": 51}, {"items": [song()], "total": 10001}):
            with patch.object(sp.provider, "api", AsyncMock(return_value=data)):
                with self.assertRaises(sp.SpotifyError):
                    await si.imports.page(p, 50)

    async def test_private_previews_and_jobs_cannot_cross_users_or_rooms(self):
        job = await self.resolved(1)
        for uid, room_id in ((9, self.room_obj.room_id), (7, "another-room")):
            with self.assertRaises(sp.SpotifyError):
                si.imports.owned_preview(job.preview_id, uid, room_id)
            with self.assertRaises(sp.SpotifyError):
                si.imports.owned_job(job.job_id, uid, room_id)

    async def test_uncertain_recordings_are_never_automatically_selected_or_queued(self):
        source = si.normalize_item(song(), 0)
        self.assertIsNone(si.suggested_recording(source, [track(title="Entirely different song")]))
        self.assertIsNone(si.suggested_recording(source, [track(title="Test Artist Test Song cover")]))
        self.assertEqual(si.suggested_recording(source, [track(title="Test Artist Test Song")]), "aaaaaaaaaaa")
        job = await self.resolved(2)
        self.assertEqual(self.room_obj.snapshot()["queue_count"], 0)
        with self.assertRaises(sp.SpotifyError):
            si.imports.start_import(job, [{"item_id": job.items[0]["source"]["item_id"], "video_id": "bbbbbbbbbbb"}], self.user)

    async def test_confirmed_import_is_idempotent_and_keeps_duplicate_source_occurrences(self):
        job = await self.resolved(2)
        choices = self.choices(job)
        si.imports.start_import(job, choices, self.user)
        await job.task
        self.assertEqual(job.status, "completed")
        self.assertEqual(job.snapshot()["queued"], 2)
        ids = [i["entry_id"] for i in job.items]
        self.assertNotEqual(ids[0], ids[1])
        self.assertEqual(self.room_obj.snapshot()["queue_count"], 2)
        si.imports.start_import(job, choices, self.user)
        self.assertEqual(self.room_obj.snapshot()["queue_count"], 2)
        for t in self.room_obj.snapshot()["up_next"]:
            self.assertEqual(t["source_name"], "Spotify")
            self.assertEqual(t["source_url"], f"https://open.spotify.com/track/{SID}")
        self.assertNotIn(ACCESS, str(job.snapshot()))

    async def test_full_queue_partial_failure_can_retry_without_losing_current(self):
        job = await self.resolved(2)
        choices = self.choices(job)
        for _ in range(49):
            rooms.add(self.room_obj, track())
        current = self.room_obj.current().entry_id
        si.imports.start_import(job, choices, self.user)
        await job.task
        self.assertEqual(job.status, "partial")
        self.assertEqual(job.snapshot()["queued"], 0)
        rooms.edit_queue(self.room_obj, "clear")
        si.imports.start_import(job, choices, self.user)
        await job.task
        self.assertEqual(job.status, "completed")
        self.assertEqual(self.room_obj.current().entry_id, current)
        self.assertEqual(self.room_obj.snapshot()["queue_count"], 2)

    async def test_cancellation_and_retry_keep_committed_progress_with_shared_limits(self):
        job = await self.resolved(3)
        choices = self.choices(job)
        limits.allow("add", 7, 3); limits.allow("add", 7, 3)
        si.imports.start_import(job, choices, self.user)
        for _ in range(40):
            if job.status == "waiting":
                break
            await asyncio.sleep(.01)
        self.assertEqual(job.status, "waiting")
        self.assertEqual(job.snapshot()["queued"], 1)
        self.assertGreater(job.retry_after, 0)
        await si.imports.cancel(job)
        self.assertEqual(job.status, "cancelled")
        limits.events.clear()
        si.imports.start_import(job, choices, self.user)
        await job.task
        self.assertEqual(job.snapshot()["queued"], 3)
        self.assertEqual(self.room_obj.snapshot()["queue_count"], 3)

    async def test_removing_membership_stops_a_background_import_before_commit(self):
        job = await self.resolved(1)
        web.is_member.return_value = False
        si.imports.start_import(job, self.choices(job), self.user)
        await job.task
        self.assertEqual(job.status, "error")
        self.assertEqual(job.snapshot()["queued"], 0)
        self.assertEqual(self.room_obj.snapshot()["queue_count"], 0)

    async def test_search_throttling_does_not_block_playback_and_disconnect_forgets_tokens(self):
        p = await self.preview(1)
        for _ in range(10):
            limits.allow("search", 7, 10)
        with patch.object(si, "search_tracks", AsyncMock()) as search:
            job = si.imports.resolve(p, list(p.items), self.user)
            for _ in range(40):
                if job.status == "waiting":
                    break
                await asyncio.sleep(.01)
            self.assertEqual(job.status, "waiting")
            search.assert_not_awaited()
            ws = type("Socket", (), {"send_json": AsyncMock()})()
            await web.handle_message(ws, self.room_obj, self.user, {"type": "control", "action": "pause"})
            self.assertEqual(self.room_obj.status, "paused")
            await si.imports.disconnect(*self.key)
            self.assertNotIn(self.key, sp.provider.connections)
            self.assertFalse(si.imports.jobs)
            self.assertFalse(si.imports.previews)

    async def test_provider_rate_limits_and_access_errors_are_sanitized(self):
        original_client = httpx.AsyncClient
        for code in (401, 403, 404, 429, 500):
            provider = sp.SpotifyProvider()
            def handler(_request, code=code):
                return httpx.Response(code, json={"error": ACCESS}, headers={"Retry-After": "7"})
            def client(**kwargs):
                return original_client(transport=httpx.MockTransport(handler), **kwargs)
            with patch.object(sp.httpx, "AsyncClient", side_effect=client):
                with self.assertRaises(sp.SpotifyError) as error:
                    await provider.http("GET", "https://api.spotify.com/v1/test")
                self.assertNotIn(ACCESS, str(error.exception))
                if code == 429:
                    self.assertEqual(error.exception.retry_after, 7)
                    with self.assertRaises(sp.SpotifyError):
                        await provider.http("GET", "https://api.spotify.com/v1/test")
