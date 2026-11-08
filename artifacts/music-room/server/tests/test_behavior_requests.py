import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from helpers import RoomCase, track
from room import web
from room.manager import now_ms, rooms
from room.rate_limit import limits


class RequestReceipts(RoomCase):
    def ws(self):
        return SimpleNamespace(send_json=AsyncMock())

    def user(self, uid=7):
        return {"id": uid, "first_name": "Listener"}

    async def test_concurrent_duplicate_add_and_reconnect_replay_add_only_once(self):
        room = self.room()
        first, second = self.ws(), self.ws()
        payload = {"type": "add", "video_id": "bbbbbbbbbbb", "request_id": "same_request"}
        async def slow(*args):
            await asyncio.sleep(.03)
            return track("bbbbbbbbbbb")
        with patch.object(web, "search_track", AsyncMock(side_effect=slow)) as search:
            await asyncio.gather(web.dispatch_request(first, room, self.user(), payload),
                                 web.dispatch_request(second, room, self.user(), payload))
            self.assertEqual(search.await_count, 1)
            self.assertEqual(room.snapshot()["queue_count"], 1)
            a, b = first.send_json.call_args.args[0], second.send_json.call_args.args[0]
            self.assertTrue(a["ok"])
            self.assertEqual(a, b)
            third = self.ws()
            await web.dispatch_request(third, room, self.user(), payload)
            self.assertEqual(third.send_json.call_args.args[0], a)
            self.assertEqual(search.await_count, 1)
            self.assertNotIn("same_request", str(web.inflight))

    async def test_rejected_add_can_retry_same_reference_after_rate_limit(self):
        room, connection = self.room(), self.ws()
        for _ in range(3):
            limits.allow("add", 7, 3)
        payload = {"type": "add", "video_id": "bbbbbbbbbbb", "request_id": "retry_me"}
        with patch.object(web, "search_track", AsyncMock(return_value=track("bbbbbbbbbbb"))) as search:
            await web.dispatch_request(connection, room, self.user(), payload)
            self.assertFalse(connection.send_json.call_args.args[0]["ok"])
            search.assert_not_awaited()
            limits.events.clear()
            await web.dispatch_request(connection, room, self.user(), payload)
            self.assertTrue(connection.send_json.call_args.args[0]["ok"])
            self.assertEqual(room.snapshot()["queue_count"], 1)

    async def test_request_reference_cannot_be_reused_for_different_payload_or_member(self):
        room, connection = self.room(), self.ws()
        payload = {"type": "control", "action": "pause", "playback_id": room.playback_id, "request_id": "one"}
        await web.dispatch_request(connection, room, self.user(), payload)
        await web.dispatch_request(connection, room, self.user(), {**payload, "action": "resume"})
        self.assertFalse(connection.send_json.call_args.args[0]["ok"])
        await web.dispatch_request(connection, room, self.user(9), payload)
        self.assertFalse(connection.send_json.call_args.args[0]["ok"])

    async def test_membership_is_rechecked_after_metadata_before_commit(self):
        room, connection = self.room(), self.ws()
        async def leave(*args):
            web.is_member.return_value = False
            return track("bbbbbbbbbbb")
        with patch.object(web, "search_track", AsyncMock(side_effect=leave)):
            await web.dispatch_request(connection, room, self.user(), {
                "type": "add", "video_id": "bbbbbbbbbbb", "request_id": "left"})
        self.assertFalse(connection.send_json.call_args.args[0]["ok"])
        self.assertEqual(room.snapshot()["queue_count"], 0)

    async def test_queue_permissions_stale_versions_and_clear_confirmation(self):
        room, connection = self.room(), self.ws()
        rooms.add(room, track("bbbbbbbbbbb"))
        payload = {"type": "queue", "action": "clear", "version": room.version, "request_id": "clear"}
        await web.dispatch_request(connection, room, self.user(9), {**payload, "confirm": True})
        self.assertFalse(connection.send_json.call_args.args[0]["ok"])
        await web.dispatch_request(connection, room, self.user(), payload)
        self.assertFalse(connection.send_json.call_args.args[0]["ok"])
        await web.dispatch_request(connection, room, self.user(), {**payload, "version": -1, "confirm": True})
        self.assertFalse(connection.send_json.call_args.args[0]["ok"])
        playback = room.playback_id
        await web.dispatch_request(connection, room, self.user(), {**payload, "confirm": True})
        self.assertTrue(connection.send_json.call_args.args[0]["ok"])
        self.assertEqual(room.snapshot()["queue_count"], 0)
        self.assertEqual(room.playback_id, playback)
        self.assertEqual(room.status, "playing")

    async def test_late_end_of_identical_video_and_old_control_cannot_skip_current(self):
        room, connection = self.room(), self.ws()
        rooms.add(room, track())
        old = room.playback_id
        old_entry = room.current().entry_id
        rooms.skip(room)
        room.started_at = now_ms() - 201000
        await web.handle_message(connection, room, self.user(), {
            "type": "ended", "playback_id": old, "entry_id": old_entry})
        self.assertIsNotNone(room.current())
        await web.dispatch_request(connection, room, self.user(), {
            "type": "control", "action": "skip", "playback_id": old, "request_id": "stale_skip"})
        self.assertFalse(connection.send_json.call_args.args[0]["ok"])
        self.assertIsNotNone(room.current())
        await web.handle_message(connection, room, self.user(), {
            "type": "ended", "playback_id": room.playback_id, "entry_id": room.current().entry_id})
        self.assertEqual(room.status, "idle")

    async def test_socket_can_ping_while_correlated_add_is_resolving(self):
        room = self.room()
        async def slow(*args):
            await asyncio.sleep(.1)
            return track("bbbbbbbbbbb")
        with patch.object(web, "search_track", AsyncMock(side_effect=slow)):
            with self.client.websocket_connect(web.settings.websocket_path) as connection:
                self.join(connection, room)
                connection.send_json({"type": "add", "video_id": "bbbbbbbbbbb", "request_id": "background"})
                connection.send_json({"type": "ping", "t0": 42})
                self.assertEqual(connection.receive_json()["type"], "pong")
                self.assertEqual(connection.receive_json()["type"], "state")
                ack = connection.receive_json()
                self.assertEqual(ack["type"], "ack")
                self.assertTrue(ack["ok"])
