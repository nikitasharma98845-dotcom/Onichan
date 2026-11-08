import json
import time
from unittest.mock import AsyncMock, patch

from starlette.websockets import WebSocketDisconnect

from helpers import RoomCase, TOKEN, signed, track
from room import web, youtube
from room.auth import InitDataError, verify_init_data
from room.config import settings
from room.manager import now_ms, rooms
from room.rate_limit import limits


class WebBehavior(RoomCase):
    async def test_auth_rejects_future_duplicate_malformed_and_missing_credentials(self):
        room = self.room()
        bad = [
            signed(room_id=room.room_id, auth_date=str(int(time.time()) + 3600)),
            signed(room_id=room.room_id, auth_date="not-a-number"),
            signed(room_id=room.room_id, user="[]"),
            signed(room_id=room.room_id, user=json.dumps({"id": True})),
            signed(room_id=room.room_id, user=json.dumps({"id": -1})),
            signed(room_id=room.room_id, user="not-json"),
            signed(room_id="../../outside"),
            signed(room_id=room.room_id) + "&auth_date=0",
            "hash",
        ]
        for payload in bad:
            with self.subTest(payload=payload[:20]), self.assertRaises(InitDataError):
                verify_init_data(payload, TOKEN)
        with self.assertRaises(InitDataError):
            verify_init_data(signed(room_id=room.room_id), "")
        self.assertEqual(verify_init_data(signed(room_id=room.room_id), TOKEN)["user"]["id"], 7)

    async def test_public_config_contains_no_token_and_uses_artifact_paths(self):
        response = self.client.get("/api/music-room/config")
        self.assertEqual(response.status_code, 200)
        config = response.json()
        self.assertNotIn(TOKEN, response.text)
        self.assertEqual(config["websocket_path"], "/music-room/ws")
        self.assertEqual(len(config["commands"]), 7)
        self.assertEqual(response.headers["cache-control"], "no-store")
        self.assertEqual(response.headers["referrer-policy"], "strict-origin-when-cross-origin")
        with patch.object(settings, "token", ""):
            config = self.client.get("/api/music-room/config").json()
            self.assertFalse(config["configured"])
            self.assertEqual(config["missing_settings"], ["BOT_TOKEN"])

    async def test_search_auth_and_membership_are_required_even_for_host(self):
        room = self.room()
        endpoint = "/api/music-room/search"
        self.assertEqual(self.client.post(endpoint, json={"initData": "bad", "query": "song"}).status_code, 401)
        web.is_member.return_value = False
        for uid in (7, 9):
            response = self.client.post(endpoint, json={
                "initData": signed(uid, room.room_id), "query": "song"})
            self.assertEqual(response.status_code, 403)
        response = self.client.post(endpoint, json={
            "initData": signed(room_id="missing"), "query": "song"})
        self.assertEqual(response.status_code, 404)

    async def test_private_web_app_room_reference_still_requires_signed_identity_and_membership(self):
        room = self.room()
        with patch.object(web, "search_tracks", AsyncMock(return_value=[track()])):
            body = {"initData": signed(), "roomId": room.room_id, "query": "song"}
            self.assertEqual(self.client.post("/api/music-room/search", json=body).status_code, 200)
            body["initData"] = "unsigned"
            self.assertEqual(self.client.post("/api/music-room/search", json=body).status_code, 401)
            body["initData"] = signed()
            web.is_member.return_value = False
            self.assertEqual(self.client.post("/api/music-room/search", json=body).status_code, 403)

    async def test_private_web_app_socket_joins_with_verified_user_and_room_query(self):
        room = self.room()
        with self.client.websocket_connect(settings.websocket_path) as connection:
            connection.send_json({"type": "join", "initData": signed(), "roomId": room.room_id})
            self.assertEqual(connection.receive_json()["room_id"], room.room_id)
            self.assertEqual(connection.receive_json()["type"], "listeners")

    async def test_signed_and_explicit_room_references_cannot_conflict(self):
        room = self.room()
        response = self.client.post("/api/music-room/search", json={
            "initData": signed(room_id=room.room_id), "roomId": "another_room", "query": "song"})
        self.assertEqual(response.status_code, 403)

    async def test_search_returns_real_adapter_results_and_enforces_rate_limit(self):
        room = self.room()
        with patch.object(web, "search_tracks", AsyncMock(return_value=[track()])) as search:
            for _ in range(10):
                response = self.client.post("/api/music-room/search", json={
                    "initData": signed(room_id=room.room_id), "query": "a song"})
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.json()["tracks"][0]["id"], "aaaaaaaaaaa")
            response = self.client.post("/api/music-room/search", json={
                "initData": signed(room_id=room.room_id), "query": "another song"})
            self.assertEqual(response.status_code, 429)
            self.assertEqual(response.headers["retry-after"], "60")
            self.assertEqual(search.await_count, 10)

    async def test_search_failures_are_explicit_and_arbitrary_urls_are_not_fetched(self):
        room = self.room()
        body = {"initData": signed(room_id=room.room_id), "query": "http://127.0.0.1/private"}
        with patch.object(youtube, "_extract") as extract:
            self.assertEqual(self.client.post("/api/music-room/search", json=body).status_code, 400)
            extract.assert_not_called()
        with patch.object(web, "search_tracks", AsyncMock(side_effect=youtube.SearchError("Search unavailable"))):
            body["query"] = "a song"
            self.assertEqual(self.client.post("/api/music-room/search", json=body).status_code, 503)

    async def test_websocket_auth_errors_close_with_explicit_codes(self):
        room = self.room()
        with self.client.websocket_connect(settings.websocket_path) as connection:
            connection.send_json({"type": "join", "initData": "bad"})
            self.assertEqual(connection.receive_json()["code"], "unauthenticated")
            with self.assertRaises(WebSocketDisconnect) as closed:
                connection.receive_json()
            self.assertEqual(closed.exception.code, 4401)
        web.is_member.return_value = False
        with self.client.websocket_connect(settings.websocket_path) as connection:
            connection.send_json({"initData": signed(room_id=room.room_id)})
            self.assertEqual(connection.receive_json()["code"], "forbidden")
            with self.assertRaises(WebSocketDisconnect) as closed:
                connection.receive_json()
            self.assertEqual(closed.exception.code, 4403)

    async def test_admin_can_control_but_guest_cannot(self):
        room = self.room()
        web.is_admin.side_effect = lambda _chat, uid: uid == 8
        with self.client.websocket_connect(settings.websocket_path) as admin:
            state = self.join(admin, room, 8)
            self.assertTrue(state["viewer"]["can_control"])
            admin.send_json({"type": "control", "action": "pause"})
            self.assertEqual(admin.receive_json()["status"], "paused")
        with self.client.websocket_connect(settings.websocket_path) as guest:
            state = self.join(guest, room, 9)
            self.assertFalse(state["viewer"]["can_control"])
            guest.send_json({"type": "control", "action": "resume"})
            self.assertIn("host", guest.receive_json()["text"])
            self.assertEqual(room.status, "paused")

    async def test_invalid_seek_and_json_do_not_disconnect_player(self):
        room = self.room()
        with self.client.websocket_connect(settings.websocket_path) as connection:
            self.join(connection, room)
            for value in (float("nan"), float("inf"), "60", True):
                connection.send_json({"type": "control", "action": "seek", "sec": value})
                self.assertEqual(connection.receive_json()["type"], "toast")
            connection.send_text("not-json")
            self.assertEqual(connection.receive_json()["type"], "toast")
            connection.send_json({"type": "control", "action": "seek", "sec": 99999})
            self.assertLessEqual(connection.receive_json()["position"], 201)
            connection.send_json({"type": "ping", "t0": 1})
            self.assertEqual(connection.receive_json()["type"], "pong")

    async def test_selected_result_addition_and_shared_add_limit(self):
        room = self.room()
        with patch.object(web, "search_track", AsyncMock(return_value=track("bbbbbbbbbbb"))) as search:
            with self.client.websocket_connect(settings.websocket_path) as connection:
                self.join(connection, room)
                connection.send_json({"type": "add", "video_id": "bbbbbbbbbbb"})
                state = connection.receive_json()
                self.assertEqual(state["up_next"][0]["id"], "bbbbbbbbbbb")
                search.assert_awaited_with("https://www.youtube.com/watch?v=bbbbbbbbbbb", "Test Listener")
                limits.allow("add", 7, 3)
                limits.allow("add", 7, 3)
                connection.send_json({"type": "add", "query": "fourth song"})
                self.assertIn("3 songs", connection.receive_json()["text"])
                self.assertEqual(search.await_count, 1)

    async def test_only_controller_embedding_errors_can_skip_and_stale_end_is_ignored(self):
        room = self.room()
        rooms.add(room, track("bbbbbbbbbbb"))
        with self.client.websocket_connect(settings.websocket_path) as connection:
            state = self.join(connection, room)
            version = state["version"]
            playback_id = state["playback_id"]
            entry_id = state["track"]["entry_id"]
            connection.send_json({"type": "embed_error", "version": version, "code": 153})
            connection.send_json({"type": "ended"})
            connection.send_json({"type": "ping", "t0": 2})
            self.assertEqual(connection.receive_json()["type"], "pong")
            self.assertEqual(room.current().id, "aaaaaaaaaaa")
            connection.send_json({"type": "embed_error", "playback_id": playback_id, "entry_id": entry_id, "code": 150})
            self.assertEqual(connection.receive_json()["track"]["id"], "bbbbbbbbbbb")
            self.assertEqual(connection.receive_json()["type"], "toast")
            connection.send_json({"type": "ended", "playback_id": playback_id, "entry_id": entry_id})
            connection.send_json({"type": "ping", "t0": 3})
            self.assertEqual(connection.receive_json()["type"], "pong")
            self.assertEqual(room.current().id, "bbbbbbbbbbb")

    async def test_multitab_listener_is_removed_only_after_last_connection(self):
        room = self.room()
        with self.client.websocket_connect(settings.websocket_path) as first:
            self.join(first, room)
            with self.client.websocket_connect(settings.websocket_path) as second:
                self.join(second, room)
                first.receive_json()
                self.assertEqual(len(room.listeners), 1)
            first.send_json({"type": "ping", "t0": 4})
            self.assertEqual(first.receive_json()["type"], "pong")
            self.assertEqual(len(room.listeners), 1)
        self.assertEqual(len(room.listeners), 0)
        self.assertNotIn(room.room_id, web.sockets)

    async def test_watchdog_advances_and_removes_expired_idle_rooms(self):
        room = self.room()
        rooms.add(room, track("bbbbbbbbbbb"))
        room.started_at = now_ms() - 210000
        await web.maintain_rooms_once()
        self.assertEqual(room.current().id, "bbbbbbbbbbb")
        rooms.skip(room)
        room.empty_since = now_ms() - 3600001
        await web.maintain_rooms_once()
        self.assertNotIn(room.room_id, rooms.rooms)

    async def test_youtube_url_allowlist_and_metadata_filters(self):
        for query in ("https://evil.example/a", "file:///etc/passwd", "//127.0.0.1/a",
                      "https://youtube.com.evil.example/watch?v=aaaaaaaaaaa",
                      "https://www.youtube.com:8443/watch?v=aaaaaaaaaaa",
                      "https://www.youtube.com/playlist?list=abc"):
            with self.subTest(query=query), self.assertRaises(ValueError):
                youtube.search_target(query, 5)
        self.assertEqual(youtube.search_target("https://youtu.be/aaaaaaaaaaa", 5),
                         "https://www.youtube.com/watch?v=aaaaaaaaaaa")
        fake = {"entries": [
            {"id": "aaaaaaaaaaa", "title": "One", "duration": 123},
            {"id": "aaaaaaaaaaa", "title": "Duplicate", "duration": 123},
            {"id": "../../bad", "title": "Bad", "duration": 200},
            {"id": "bbbbbbbbbbb", "title": "Live", "duration": 200, "is_live": True},
            {"id": "ccccccccccc", "title": "Too long", "duration": 15000},
        ]}
        with patch.object(youtube.yt_dlp, "YoutubeDL") as extractor:
            extractor.return_value.__enter__.return_value.extract_info.return_value = fake
            result = youtube._extract("ytsearch5:test", 5, "Host")
        self.assertEqual([item.id for item in result], ["aaaaaaaaaaa"])

    async def test_selected_metadata_cache_avoids_second_fetch_and_keeps_actor_private(self):
        with patch.object(youtube, "_extract", return_value=[track()]) as extract:
            await youtube.search_tracks("a song", "First Listener")
            result = await youtube.search_track("https://youtu.be/aaaaaaaaaaa", "Second Listener")
            self.assertEqual(extract.call_count, 1)
            self.assertEqual(result.added_by, "Second Listener")
            self.assertIsNone(youtube._cache["aaaaaaaaaaa"][1].added_by)
