# Music Room in the existing Onichan bot

Music Room uses the **existing Onichan Telegram bot and its `BOT_TOKEN`**.
There is no separate music bot and no second Telegram poller.
The previous `MUSIC_ROOM_BOT_TOKEN` is not used.

## How it works

- Onichan's existing poller registers the music commands in
  `bot_src/modules/music_room_bridge.py`.
- The web service at `/music-room/` owns the one shared room/queue manager.
  Bot commands are handed to it over a local, HMAC-signed endpoint with
  timestamp and replay protection. Only music commands are accepted.
- The music service's Bot API client can reply and check group membership,
  but never calls `getUpdates` or starts an updater.
- The other Onichan commands, normal `/start`, referrals and AI music generation
  are unchanged. Existing Telegram command-menu entries are preserved.

## Join flow

1. Add your **existing bot** as an administrator of the Telegram group.
2. Send `/rsong song name` in the group.
3. Open **Join Music Room**. It opens the existing bot's private chat with a
   music-specific start payload.
4. Tap **Start** if Telegram asks, then tap **Open Music Room**.
5. Enable sound in the player.

The private Web App button launches the actual HTTPS player directly. A named
BotFather Mini App such as `/room` is **not required**.
Ordinary `/start` and unrelated deep-link payloads still use Onichan's handler.

The Web App verifies signed Telegram initData using the existing bot token.
The room reference in its URL only selects a room: group membership is checked
on the server for everyone, and host/admin authorization gates controls.
It cannot be used as a sign-in bypass.

## Commands

| Command | Action |
| --- | --- |
| `/rsong [song or YouTube link]` | Create/reuse the group's room and return its join link. A song starts if idle, otherwise it joins the queue. |
| `/rplay <song or YouTube link>` | Add a song. |
| `/rpause` · `/rresume` · `/rskip` | Host/group-admin playback controls. |
| `/rlisteners` | Show connected listeners. |
| `/rend` | End the room (host/admin). |

The visible official YouTube player uses server timestamps, clock-offset pings
and drift correction. Each listener enables sound on their own device.
YouTube availability and embedding restrictions vary by video and region.

## Configuration

- `BOT_TOKEN`: the existing bot token, already used by Onichan.
- `MUSIC_ROOM_PUBLIC_URL`: full HTTPS URL ending in `/music-room/room`.
  Development defaults to the current development domain. Set the actual
  published URL explicitly before using the published service.
- `MUSIC_ROOM_INTERNAL_URL`: optional local service origin; defaults to
  `http://127.0.0.1:22874`. Only loopback HTTP endpoints are accepted.
- The managed music service supplies `PORT=22874` and `BASE_PATH=/music-room/`.

Keep the existing Onichan development poller and its production poller mutually
exclusive. The Music Room service itself has **no poller to conflict with them**.

Rooms and queues remain memory-only and reset when the music web service
restarts. Limits: one room/group, 200 rooms, 50 queued/current tracks, three
additions/user/minute, ten authenticated searches/user/minute.
Search fetches YouTube metadata only; no arbitrary URLs, audio downloads,
credentials or cookies are accepted.

## Development and tests

```sh
pnpm --filter @workspace/music-room run dev
pnpm --filter @workspace/music-room run typecheck
pnpm --filter @workspace/music-room test
```

Run Onichan through its existing `Onichan Bot` workflow. Restart both it and the
music web service after integration changes; do not start another bot process.
Python uses the root `pyproject.toml`, `uv.lock` and existing Python 3.14 runtime.

The tests use synthetic bot tokens and signed initData, a fake Bot API client,
and mocked music metadata. They exercise the existing-poller handoff, launch
button, command dispatch, shared state, permissions and private Web App auth.
They never poll or modify a real Telegram group.
