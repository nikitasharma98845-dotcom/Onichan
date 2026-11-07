"""Single-worker server: rooms and the dedicated Telegram poller share memory."""

import logging
import os

import uvicorn


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    # Telegram API URLs contain tokens; never put HTTP client request URLs in logs.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)
    uvicorn.run("room.web:app", host="0.0.0.0", port=int(os.environ.get("PORT", "22874")),
                proxy_headers=True, access_log=False, ws_max_size=32768)
