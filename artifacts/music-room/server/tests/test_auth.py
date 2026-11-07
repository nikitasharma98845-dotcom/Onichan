import os
import hashlib, hmac, json, time, sys
from urllib.parse import urlencode
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from room.auth import verify_init_data, InitDataError

TOKEN = "123456:ABCdefTest"
def make(fields):
    dcs = "\n".join(f"{k}={v}" for k, v in sorted(fields.items()))
    secret = hmac.new(b"WebAppData", TOKEN.encode(), hashlib.sha256).digest()
    h = hmac.new(secret, dcs.encode(), hashlib.sha256).hexdigest()
    return urlencode({**fields, "hash": h})

f = {"user": json.dumps({"id": 42, "first_name": "Ravi", "username": "ravi_k"}, separators=(",", ":")),
     "auth_date": str(int(time.time())), "start_param": "r_abc123", "chat_type": "supergroup", "chat_instance": "-99"}
good = make(f)
print("good ->", verify_init_data(good, TOKEN))
try: verify_init_data(good.replace("Ravi", "Hack"), TOKEN); raise AssertionError("tamper accepted")
except InitDataError as e: print("tamper ->", e)
old = make({**f, "auth_date": str(int(time.time()) - 90000)})
try: verify_init_data(old, TOKEN); raise AssertionError("expired authentication accepted")
except InitDataError as e: print("old ->", e)
try: verify_init_data(good, "999:other"); raise AssertionError("wrong token accepted")
except InitDataError as e: print("wrong token ->", e)
