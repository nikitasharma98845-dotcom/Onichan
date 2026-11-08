import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from helpers import RoomCase, signed, track
from room import audio_links, web
from room.manager import now_ms, rooms
from room.rate_limit import limits


URL = "https://media.example.com/recording.mp3"
PUBLIC = ["93.184.215.14"]


class AudioBehavior(RoomCase):
    def payload(self, **changes):
        return {
            "type": "add_audio", "url": URL, "title": "Shared recording",
            "duration_sec": 200, "can_share": True, **changes,
        }

    def ws(self):
        return SimpleNamespace(send_json=AsyncMock())

    def user(self, uid=7):
        return {"id": uid, "first_name": "Test listener"}

    async def test_accepts_only_direct_public_https_audio_without_extraction(self):
        with patch.object(audio_links, "public_addresses", AsyncMock(return_value=PUBLIC)) as dns:
            for ext in (".mp3", ".m4a", ".aac", ".ogg", ".opus", ".wav", ".MP3"):
                url = "https://media.example.com/recording" + ext
                self.assertEqual(await audio_links.validate_audio_url(url), url)
            self.assertEqual(dns.await_count, 7)

    async def test_invalid_private_provider_and_non_audio_links_never_reach_dns(self):
        invalid = [
            None, "", "http://media.example.com/a.mp3", "file:///tmp/a.mp3",
            "data:audio/mp3,abc", "javascript:alert(1)", "https://user:pass@media.example.com/a.mp3",
            "https://media.example.com:8443/a.mp3", "https://media.example.com/a.mp3#fragment",
            "https://127.0.0.1/a.mp3", "https://10.0.0.2/a.mp3",
            "https://169.254.169.254/a.mp3", "https://[::1]/a.mp3",
            "https://[::ffff:127.0.0.1]/a.mp3", "https://localhost/a.mp3",
            "https://host.local/a.mp3", "https://foo.internal/a.mp3", "https://host.invalid/a.mp3",
            "https://youtube.com/a.mp3", "https://www.youtube.com./a.mp3",
            "https://youtu.be/aaaaaaaaaaa", "https://r1.googlevideo.com/a.mp3",
            "https://open.spotify.com/a.mp3", "https://i.scdn.co/a.mp3",
            "https://media.example.com/page", "https://media.example.com/a.mp4",
            "https://media.example.com/a.webm", "https://media.example.com/a.mp3\n?q=x",
            "https://media.example.com\\@localhost/a.mp3", "https://[bad]/a.mp3",
            "https://media.example.com:bad/a.mp3", "https://" + "a" * 1400 + "/a.mp3",
        ]
        with patch.object(audio_links, "public_addresses", AsyncMock(return_value=PUBLIC)) as dns:
            for url in invalid:
                with self.subTest(url=str(url)[:60]), self.assertRaises(ValueError):
                    await audio_links.validate_audio_url(url)
            dns.assert_not_awaited()

    async def test_dns_must_resolve_exclusively_public_addresses(self):
        for addresses in ([], ["127.0.0.1"], ["10.0.0.1"], ["169.254.169.254"],
                          PUBLIC + ["::1"], ["not-an-address"]):
            with self.subTest(addresses=addresses):
                with patch.object(audio_links, "public_addresses", AsyncMock(return_value=addresses)):
                    with self.assertRaises(ValueError):
                        await audio_links.validate_audio_url(URL)

    async def test_numeric_loopback_hostname_is_caught_after_dns(self):
        with patch.object(audio_links, "public_addresses", AsyncMock(return_value=["127.0.0.1"])):
            with self.assertRaises(ValueError):
                await audio_links.validate_audio_url("https://2130706433/a.mp3")

    async def test_metadata_bounds_and_explicit_sharing_consent(self):
        invalid = [
            {"can_share": False}, {"can_share": 1}, {"title": ""}, {"title": "x" * 201},
            {"duration_sec": True}, {"duration_sec": 0}, {"duration_sec": -1},
            {"duration_sec": 200.5}, {"duration_sec": "200"}, {"duration_sec": 14401},
            {"duration_sec": float("inf")}, {"duration_sec": float("nan")},
        ]
        with patch.object(audio_links, "public_addresses", AsyncMock(return_value=PUBLIC)) as dns:
            for change in invalid:
                with self.subTest(change=change), self.assertRaises(ValueError):
                    await audio_links.audio_track(self.payload(**change), "Listener")
            dns.assert_not_awaited()
            result = await audio_links.audio_track(self.payload(title="  Shared   recording  "), "Listener")
        self.assertEqual(result.media_type, "audio")
        self.assertEqual(result.audio_url, URL)
        self.assertEqual(result.title, "Shared recording")
        self.assertEqual(result.added_by, "Listener")
        self.assertIsNone(result.entry_id)
        self.assertIsNone(result.source_url)

    async def test_http_validation_auth_membership_consent_and_shape(self):
        room = self.room()
        endpoint = "/api/music-room/audio/validate"
        body = {"initData": signed(room_id=room.room_id), "roomId": room.room_id,
                "url": URL, "can_share": True}
        with patch.object(audio_links, "public_addresses", AsyncMock(return_value=PUBLIC)) as dns:
            self.assertEqual(self.client.post(endpoint, json={**body, "initData": "bad"}).status_code, 401)
            web.is_member.return_value = False
            self.assertEqual(self.client.post(endpoint, json=body).status_code, 403)
            web.is_member.return_value = True
            self.assertEqual(self.client.post(endpoint, json={**body, "can_share": False}).status_code, 400)
            self.assertEqual(self.client.post(endpoint, json={**body, "can_share": 1}).status_code, 422)
            self.assertEqual(self.client.post(endpoint, json={**body, "roomId": "another"}).status_code, 403)
            dns.assert_not_awaited()
            response = self.client.post(endpoint, json=body)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json(), {"url": URL})
            self.assertEqual(response.headers["cache-control"], "no-store")
            self.assertEqual(len(room.queue), 1)  # Validation never queues.

    async def test_http_validation_reports_unavailable_and_rate_limited(self):
        room = self.room()
        body = {"initData": signed(room_id=room.room_id), "roomId": room.room_id,
                "url": URL, "can_share": True}
        endpoint = "/api/music-room/audio/validate"
        with patch.object(audio_links, "public_addresses", AsyncMock(side_effect=ValueError("Host unavailable"))):
            response = self.client.post(endpoint, json=body)
            self.assertEqual(response.status_code, 400)
            self.assertEqual(response.json()["detail"], "Host unavailable")
        limits.events.clear()
        with patch.object(audio_links, "public_addresses", AsyncMock(return_value=PUBLIC)) as dns:
            for _ in range(10):
                self.assertEqual(self.client.post(endpoint, json=body).status_code, 200)
            response = self.client.post(endpoint, json=body)
            self.assertEqual(response.status_code, 429)
            self.assertEqual(response.headers["retry-after"], "60")
            self.assertEqual(dns.await_count, 10)

    async def test_audio_add_is_correlated_idempotent_and_broadcasts_real_source(self):
        room, connection = self.room(), self.ws()
        payload = self.payload(request_id="audio_request")
        with patch.object(audio_links, "public_addresses", AsyncMock(return_value=PUBLIC)) as dns:
            await asyncio.gather(
                web.dispatch_request(connection, room, self.user(), payload),
                web.dispatch_request(connection, room, self.user(), payload),
            )
            await web.dispatch_request(connection, room, self.user(), payload)
            self.assertEqual(dns.await_count, 1)
        self.assertEqual(len(room.queue), 2)
        ack = connection.send_json.call_args.args[0]
        self.assertTrue(ack["ok"])
        entry = room.snapshot()["up_next"][0]
        self.assertEqual(entry["entry_id"], ack["entry_id"])
        self.assertEqual(entry["audio_url"], URL)
        self.assertEqual(entry["media_type"], "audio")
        self.assertEqual(entry["added_by"], "Test listener")
        self.assertEqual(room.current().media_type, "video")

    async def test_audio_and_video_share_existing_add_limit(self):
        room, connection = self.room(), self.ws()
        for _ in range(3):
            limits.allow("add", 7, 3)
        with patch.object(audio_links, "public_addresses", AsyncMock(return_value=PUBLIC)) as dns:
            await web.dispatch_request(connection, room, self.user(), self.payload(request_id="limited"))
            self.assertFalse(connection.send_json.call_args.args[0]["ok"])
            self.assertEqual(len(room.queue), 1)
            dns.assert_not_awaited()

    async def test_membership_checked_again_after_dns_and_queue_limit_preserved(self):
        room, connection = self.room(), self.ws()
        async def leave(_host):
            web.is_member.return_value = False
            return PUBLIC
        with patch.object(audio_links, "public_addresses", AsyncMock(side_effect=leave)):
            await web.dispatch_request(connection, room, self.user(), self.payload(request_id="leave"))
        self.assertFalse(connection.send_json.call_args.args[0]["ok"])
        self.assertEqual(len(room.queue), 1)
        web.is_member.return_value = True
        for _ in range(49):
            rooms.add(room, track())
        with patch.object(audio_links, "public_addresses", AsyncMock(return_value=PUBLIC)):
            await web.dispatch_request(connection, room, self.user(), self.payload(request_id="full"))
        self.assertFalse(connection.send_json.call_args.args[0]["ok"])
        self.assertEqual(len(room.queue), 50)

    async def test_mixed_queue_controls_roles_and_stale_audio_events(self):
        room, connection = self.room(with_track=False), self.ws()
        with patch.object(audio_links, "public_addresses", AsyncMock(return_value=PUBLIC)):
            audio = await audio_links.audio_track(self.payload(), "Listener")
        rooms.add(room, audio)
        rooms.add(room, track())
        old_epoch, old_entry = room.playback_id, room.current().entry_id
        await web.dispatch_request(connection, room, self.user(9), {
            "type": "control", "action": "pause", "request_id": "guest",
            "playback_id": room.playback_id,
        })
        self.assertFalse(connection.send_json.call_args.args[0]["ok"])
        self.assertEqual(room.status, "playing")
        await web.handle_message(connection, room, self.user(), {
            "type": "embed_error", "code": 100, "playback_id": old_epoch, "entry_id": old_entry,
        })
        self.assertEqual(room.current().media_type, "audio")
        rooms.seek(room, 25)
        await web.handle_message(connection, room, self.user(), {
            "type": "ended", "playback_id": old_epoch, "entry_id": old_entry,
        })
        self.assertEqual(room.current().media_type, "audio")
        room.started_at = now_ms() - 201000
        await web.handle_message(connection, room, self.user(), {
            "type": "ended", "playback_id": room.playback_id, "entry_id": old_entry,
        })
        self.assertEqual(room.current().media_type, "video")
        rooms.previous(room)
        self.assertEqual(room.current().media_type, "audio")
        self.assertNotEqual(room.playback_id, old_epoch)
