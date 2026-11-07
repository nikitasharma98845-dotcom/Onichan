import hashlib, hmac, json, os, sys, time
from urllib.parse import urlencode
os.environ["MUSIC_ROOM_BOT_TOKEN"] = TOKEN = "123456:ABCdefTest"
os.environ["MUSIC_ROOM_DISABLE_POLLING"] = "1"
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect
from room import web
from room.manager import rooms, Track

async def member(_chat, _uid):
    return True

web.is_member = member
PREFIX = web.settings.prefix
WS = web.settings.websocket_path

def init_data(uid, name, room_id, token=TOKEN):
    f = {"user": json.dumps({"id": uid, "first_name": name, "username": name.lower()}), "auth_date": str(int(time.time())), "start_param": room_id}
    dcs = "\n".join(f"{k}={v}" for k, v in sorted(f.items()))
    h = hmac.new(hmac.new(b"WebAppData", token.encode(), hashlib.sha256).digest(), dcs.encode(), hashlib.sha256).hexdigest()
    return urlencode({**f, "hash": h})

room = rooms.get_or_create(-100, 7)
rooms.add(room, Track("aaa", "Song A", 200)); rooms.add(room, Track("bbb", "Song B", 180))
c = TestClient(web.app)
assert c.get(PREFIX + "/health").json()["rooms"] == 1
assert "Music Room" in c.get(PREFIX + "/room").text

# bad signature -> 4401
with c.websocket_connect(WS) as bad:
    bad.send_json({"type": "join", "initData": init_data(9, "X", room.room_id, token="1:wrong")})
    assert bad.receive_json()["code"] == "unauthenticated"
    try: bad.receive_json(); raise AssertionError("bad signature accepted")
    except WebSocketDisconnect as e: assert e.code == 4401

with c.websocket_connect(WS) as host:
    host.send_json({"type": "join", "initData": init_data(7, "Host", room.room_id)})
    s = host.receive_json(); assert s["type"] == "state" and s["track"]["id"] == "aaa" and s["status"] == "playing"
    l = host.receive_json(); assert [u["id"] for u in l["listeners"]] == [7]
    with c.websocket_connect(WS) as guest:
        guest.send_json({"type": "join", "initData": init_data(9, "Guest", room.room_id)})
        assert guest.receive_json()["type"] == "state"
        lg = guest.receive_json(); lh = host.receive_json()
        assert [u["id"] for u in lg["listeners"]] == [7, 9] == [u["id"] for u in lh["listeners"]]
        print("listeners:", [(u["first_name"], u["username"], u["id"], u["is_host"]) for u in lh["listeners"]])
        # ping
        guest.send_json({"type": "ping", "t0": 1}); p = guest.receive_json(); assert p["type"] == "pong" and p["server_now"] > 0
        # guest can't control; early 'ended' ignored -> nothing broadcast; prove by host pause being next msg
        guest.send_json({"type": "control", "action": "skip"})
        assert "host" in guest.receive_json()["text"]
        guest.send_json({"type": "ended", "version": room.version})
        host.send_json({"type": "control", "action": "pause"})
        a = guest.receive_json(); b = host.receive_json()
        assert a["status"] == b["status"] == "paused" and a["track"]["id"] == "aaa", a
        print("guest skip + early ended ignored; host pause ->", a["status"], a["track"]["id"])
        host.send_json({"type": "control", "action": "skip"})
        a = guest.receive_json(); host.receive_json(); assert a["track"]["id"] == "bbb" and a["status"] == "playing"
        print("host skip ->", a["track"]["id"])
    lh = host.receive_json(); assert [u["id"] for u in lh["listeners"]] == [7]
    print("guest left ->", [u["id"] for u in lh["listeners"]])

# unknown room
with c.websocket_connect(WS) as x:
    x.send_json({"type": "join", "initData": init_data(9, "X", "rnope")})
    assert x.receive_json()["code"] == "room_not_found"
rooms.close(room)
print("ALL OK")
