# Music Room

A separate Telegram Mini App at `/music-room/`, adapted from the uploaded
`music-room-starter` archive. FastAPI, the Telegram Bot API poller, and the
in-memory room manager run in **one process**, serving the React/Vite build.
It does not reuse or modify the Onichan bot session.

## Connect a bot

1. Create a **separate** Telegram bot with BotFather. Save its token as
   `MUSIC_ROOM_BOT_TOKEN` through Replit Secrets. Do not paste it into chat or
   files, and do not reuse `BOT_TOKEN` (Onichan's active poller).
2. Optional nonsecret settings: `MUSIC_ROOM_APP_SHORT_NAME` (defaults to `room`)
   and `MUSIC_ROOM_BOT_USERNAME` (normally discovered automatically).
   No Telegram `API_ID` or `API_HASH` is needed.
3. Start the managed **artifacts/music-room: web** workflow. Without a token,
   the web app runs in an explicit setup state; it does not fake authentication.
4. Before using room links, configure a named Mini App in BotFather, short name
   `room` (or the configured short name). Its HTTPS URL must point to
   `/music-room/room` on the domain where this app is running.
   Public publishing and BotFather changes are separate owner actions.
5. Add the bot as an administrator of your Telegram group. This lets it verify
   group membership when someone opens a room link.

Only one running environment may poll a given bot token. Stop development
polling before running that same Music Room token in a published environment.
`MUSIC_ROOM_DISABLE_POLLING=1` disables this app's poller without weakening auth.

## Commands

| Command | Action |
| --- | --- |
| `/rsong [song or YouTube link]` | Create/reuse the group's room and return its join link. A song starts immediately if the queue is idle; otherwise it joins the queue. |
| `/rplay <song or YouTube link>` | Add a song to the shared queue. |
| `/rpause` | Pause for everyone (host/admin). |
| `/rresume` | Resume for everyone (host/admin). |
| `/rskip` | Advance the queue (host/admin). |
| `/rlisteners` | List connected listeners' names, usernames, and Telegram IDs. |
| `/rend` | End the room and disconnect its players (host/admin). |

Members can search and add music in the Mini App. The host is the person who
first opens that group's room. The official, visible YouTube player handles
playback; each listener taps once to enable sound on their own device.
Playback uses server timestamps, clock-offset pings, periodic drift correction,
and fresh state on reconnect. Unavailable/non-embeddable tracks can be skipped
by the host or admins. YouTube availability varies by region and video.

## Data and limits

- Rooms, queues and listeners are **memory-only**. A restart ends all rooms.
- One room per group, up to 200 simultaneous groups, 50 queued/current tracks.
- Three additions per user per minute across bot commands and WebSockets;
  ten authenticated searches per user per minute.
- Search fetches metadata only. No audio downloads, arbitrary remote URLs,
  credentials or cookies are accepted.
- Server-verified Telegram initData is required for search and room access.
  Signed room references, group membership and host/admin permissions are
  checked on the server. There is no guest/demo auth bypass.

## Development and verification

```sh
pnpm --filter @workspace/music-room run dev
pnpm --filter @workspace/music-room run typecheck
pnpm --filter @workspace/music-room test
```

The managed service supplies `PORT=22874` and `BASE_PATH=/music-room/`.
Development builds the frontend before starting FastAPI; restart the managed
workflow after changes. Production uses the same single-process architecture.
Python dependencies live in the root `pyproject.toml` / `uv.lock` and use the
project's existing Python 3.14 runtime. Use `scripts/uv314.sh` for this runtime.

REST endpoints live under `/api/music-room`; the WebSocket endpoint is
`/music-room/ws`. Public health is `/music-room/health`. These paths are
explicitly registered on this artifact so they do not reach the other app.
REST types and React Query hooks come from the shared OpenAPI code generator.

Tests use synthetic Telegram signatures, fake Telegram replies and mocked
YouTube metadata. They never poll a real bot, log in as a user, or modify a
Telegram group. A live Telegram WebView/device check still requires the owner
to connect the dedicated token and configure the Mini App.
