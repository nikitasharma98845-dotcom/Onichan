"""Deterministic state tests; no provider, Telegram or real media access."""

import unittest
from room.manager import QUEUE_LIMIT, RoomManager, Track


class PlayerState(unittest.TestCase):
    def setUp(self):
        self.m = RoomManager()
        self.r = self.m.get_or_create(-100, 7)

    def add(self, name="Song", video="aaaaaaaaaaa"):
        self.m.add(self.r, Track(video, name, 200))
        return self.r.queue[-1]

    def test_duplicate_recordings_have_distinct_immutable_queue_identity(self):
        original = Track("aaaaaaaaaaa", "Same recording", 200)
        self.m.add(self.r, original)
        self.m.add(self.r, original)
        a, b = self.r.queue
        self.assertNotEqual(a.entry_id, b.entry_id)
        self.assertIsNone(original.entry_id)
        self.assertEqual(a.id, b.id)

    def test_snapshot_shows_every_pending_entry_and_modes(self):
        for i in range(50):
            self.add(str(i))
        state = self.r.snapshot()
        self.assertEqual(len(state["up_next"]), 49)
        self.assertEqual(state["queue_count"], 49)
        self.assertEqual(state["repeat"], "off")
        self.assertFalse(state["shuffle"])
        with self.assertRaises(ValueError):
            self.add("Overflow")

    def test_history_is_retained_and_bounded_under_continued_requests(self):
        for i in range(120):
            self.add(str(i))
            self.m.skip(self.r)
        self.assertLessEqual(len(self.r.queue), QUEUE_LIMIT)
        self.m.previous(self.r)
        self.assertEqual(self.r.current().title, "119")

    def test_previous_restarts_after_three_seconds_then_visits_history(self):
        self.add("A"); self.add("B")
        self.m.skip(self.r)
        self.m.seek(self.r, 12)
        old = self.r.playback_id
        self.m.previous(self.r)
        self.assertEqual(self.r.current().title, "B")
        self.assertLess(self.r.position(), .1)
        self.assertNotEqual(old, self.r.playback_id)
        self.m.previous(self.r)
        self.assertEqual(self.r.current().title, "A")
        self.assertEqual([t["title"] for t in self.r.snapshot()["up_next"]], ["B"])

    def test_previous_and_next_preserve_paused_playback(self):
        self.add("A"); self.add("B")
        self.m.pause(self.r)
        self.m.skip(self.r)
        self.assertEqual(self.r.status, "paused")
        self.m.previous(self.r)
        self.assertEqual(self.r.current().title, "A")
        self.assertEqual(self.r.status, "paused")
        self.assertEqual(self.r.position(), 0)

    def test_previous_first_track_and_idle_boundaries(self):
        with self.assertRaises(ValueError):
            self.m.previous(self.r)
        self.add("A")
        self.m.previous(self.r)
        self.assertEqual(self.r.current().title, "A")
        self.m.skip(self.r)
        self.assertEqual(self.r.status, "idle")
        self.m.previous(self.r)
        self.assertEqual(self.r.current().title, "A")

    def test_repeat_one_natural_end_changes_playback_not_entry(self):
        self.add("A"); self.add("B")
        entry, old = self.r.current().entry_id, self.r.playback_id
        self.m.set_repeat(self.r, "one")
        self.assertTrue(self.m.skip(self.r, playback_id=old, natural=True))
        self.assertEqual(self.r.current().entry_id, entry)
        self.assertNotEqual(self.r.playback_id, old)
        self.assertFalse(self.m.skip(self.r, playback_id=old, natural=True))
        self.m.skip(self.r)
        self.assertEqual(self.r.current().title, "B")

    def test_repeat_all_loops_retained_set_with_fresh_playback_identity(self):
        self.add("A"); self.add("B")
        self.m.set_repeat(self.r, "all")
        self.m.skip(self.r)
        last = self.r.playback_id
        self.m.skip(self.r, natural=True)
        self.assertEqual(self.r.current().title, "A")
        self.assertNotEqual(self.r.playback_id, last)
        self.m.previous(self.r)
        self.assertEqual(self.r.current().title, "B")

    def test_unavailable_entry_is_removed_even_with_repeat_one(self):
        self.add("A")
        self.m.set_repeat(self.r, "one")
        self.m.skip(self.r, playback_id=self.r.playback_id, unavailable=True)
        self.assertIsNone(self.r.current())
        self.assertEqual(self.r.status, "idle")

    def test_shuffle_keeps_current_and_can_restore_pending_order(self):
        for i in range(10):
            self.add(str(i))
        original = [t.entry_id for t in self.r.queue]
        old = self.r.playback_id
        self.m.set_shuffle(self.r, True)
        self.assertEqual(self.r.current().entry_id, original[0])
        self.assertEqual(set(t.entry_id for t in self.r.queue), set(original))
        self.assertEqual(self.r.playback_id, old)
        self.m.set_shuffle(self.r, False)
        self.assertEqual([t.entry_id for t in self.r.queue], original)

    def test_play_selected_preserves_other_pending_entries(self):
        self.add("A"); self.add("B"); selected = self.add("C"); self.add("D")
        self.m.pause(self.r)
        self.m.edit_queue(self.r, "play", selected.entry_id)
        self.assertEqual(self.r.current().title, "C")
        self.assertEqual([t["title"] for t in self.r.snapshot()["up_next"]], ["B", "D"])
        self.assertEqual(self.r.status, "playing")

    def test_move_next_reorder_and_remove_use_occurrence_not_video_id(self):
        self.add("A"); first = self.add("Duplicate"); second = self.add("Duplicate")
        self.m.edit_queue(self.r, "next", second.entry_id)
        self.assertEqual(self.r.queue[1].entry_id, second.entry_id)
        self.m.edit_queue(self.r, "move", second.entry_id, 1)
        self.assertEqual(self.r.queue[1].entry_id, first.entry_id)
        self.m.edit_queue(self.r, "remove", first.entry_id)
        self.assertEqual(self.r.queue[1].entry_id, second.entry_id)
        with self.assertRaises(ValueError):
            self.m.edit_queue(self.r, "move", second.entry_id, True)
        with self.assertRaises(ValueError):
            self.m.edit_queue(self.r, "remove", self.r.current().entry_id)

    def test_clear_upcoming_does_not_restart_or_stop_current(self):
        self.add("A"); self.add("B")
        self.m.seek(self.r, 20)
        playback = self.r.playback_id
        self.m.edit_queue(self.r, "clear")
        self.assertEqual(self.r.current().title, "A")
        self.assertEqual(self.r.playback_id, playback)
        self.assertGreaterEqual(self.r.position(), 20)
        self.assertEqual(self.r.snapshot()["queue_count"], 0)

    def test_queue_edits_dont_invalidate_playback_but_seek_does(self):
        self.add("A")
        playback = self.r.playback_id
        self.add("B")
        self.m.set_repeat(self.r, "one")
        self.assertEqual(self.r.playback_id, playback)
        self.m.seek(self.r, 199)
        self.assertNotEqual(self.r.playback_id, playback)
        for invalid in (float("nan"), float("inf")):
            with self.assertRaises(ValueError):
                self.m.seek(self.r, invalid)

    def test_late_close_of_old_room_cannot_remove_replacement_room(self):
        old = self.r
        self.m.close(old)
        new = self.m.get_or_create(-100, 7)
        self.m.close(old)
        self.assertIs(self.m.get_or_create(-100, 8), new)
