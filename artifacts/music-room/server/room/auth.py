import hashlib
import hmac
import json
import re
import time
from urllib.parse import parse_qsl

MAX_AGE = 24 * 3600  # initData 24 ghante se purana ho to reject


class InitDataError(Exception):
    pass


def verify_init_data(init_data: str, bot_token: str, max_age: int = MAX_AGE) -> dict:
    """Verify Telegram's signed Mini App payload; never trust initDataUnsafe."""
    if not bot_token or not isinstance(init_data, str) or not 0 < len(init_data) <= 16384:
        raise InitDataError("Telegram authentication required")
    try:
        entries = parse_qsl(init_data, keep_blank_values=True, strict_parsing=True,
                            max_num_fields=32)
    except ValueError as exc:
        raise InitDataError("Malformed authentication data") from exc
    pairs = dict(entries)
    if len(pairs) != len(entries):
        raise InitDataError("Duplicate authentication fields")
    received_hash = pairs.pop("hash", None)
    if not received_hash or not re.fullmatch(r"[0-9a-fA-F]{64}", received_hash):
        raise InitDataError("Invalid authentication signature")

    data_check_string = "\n".join(f"{k}={v}" for k, v in sorted(pairs.items()))
    secret_key = hmac.new(b"WebAppData", bot_token.encode(), hashlib.sha256).digest()
    calc_hash = hmac.new(secret_key, data_check_string.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(calc_hash, received_hash.lower()):
        raise InitDataError("Invalid authentication signature")

    try:
        auth_date = int(pairs.get("auth_date", "0"))
        user = json.loads(pairs.get("user", "{}"))
    except (ValueError, TypeError) as exc:
        raise InitDataError("Malformed authentication data") from exc
    age = time.time() - auth_date
    if age > max_age or age < -30:
        raise InitDataError("Authentication expired; reopen the room in Telegram")

    if (not isinstance(user, dict) or type(user.get("id")) is not int
            or not 0 < user["id"] < 2**53):
        raise InitDataError("Invalid Telegram user")
    room_id = pairs.get("start_param")
    if room_id is not None and not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", room_id):
        raise InitDataError("Invalid room reference")
    photo = user.get("photo_url")
    if not isinstance(photo, str) or not photo.startswith("https://"):
        photo = None
    return {
        "user": {
            "id": user["id"],
            "first_name": str(user.get("first_name") or "Listener")[:100],
            "username": str(user["username"])[:64] if user.get("username") else None,
            "photo_url": photo,
        },
        "room_id": room_id,
    }
