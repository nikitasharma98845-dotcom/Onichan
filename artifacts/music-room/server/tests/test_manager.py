import os
import sys, time; sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from room.manager import RoomManager, Track
m = RoomManager()
r = m.get_or_create(-100, 7)
assert m.get_or_create(-100, 8) is r
m.add(r, Track("aaa", "Song A", 200)); assert r.status == "playing" and r.current().id == "aaa"
pos_in_queue = m.add(r, Track("bbb", "Song B", 180)); assert pos_in_queue == 1
time.sleep(0.3); p = r.position(); assert 0.25 < p < 0.6, p
m.pause(r); pp = r.paused_pos; time.sleep(0.2); assert r.position() == pp
m.resume(r); assert abs(r.position() - pp) < 0.05
v = r.version
assert m.skip(r, expected_version=v) and r.current().id == "bbb"
assert not m.skip(r, expected_version=v)   # duplicate ended ignored
assert r.current().id == "bbb"
m.seek(r, 60); assert 59.9 < r.position() < 60.2
m.skip(r); assert r.status == "idle" and r.current() is None
m.add(r, Track("ccc", "Song C", 100)); assert r.status == "playing" and r.current().id == "ccc"
print("manager ok", r.snapshot()["track"]["id"], len(r.room_id))
