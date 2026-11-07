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
3. Open **Join Music Room**. The existing bot's Main Mini App opens directly
   with a namespaced `startapp=music_<room-id>` payload.
4. Enable sound in the player.

The existing Main Mini App must point at the **public published project URL**.
The root entry routes music parameters to `/music-room/room`, preserving the
signed Telegram fragment. It leaves normal homepage visits and other launch
payloads alone. Pointing the Main Mini App directly at the public player URL
also works. A separately named BotFather app such as `/room` is not required.

Bot API `getMe.has_main_web_app` detects whether a Main Mini App is enabled,
but does not expose or update its configured URL. If that URL still points to
a private development preview, the owner must change it in BotFather.
Changing `MUSIC_ROOM_PUBLIC_URL` alone cannot change BotFather's setting.

Old private `/start mr_<room>` links remain compatible: the bot sends a
public HTTPS **Open Music Room** Web App button. If Main Mini App is disabled,
the fallback is honestly labeled **Open Player in Bot**, not a direct join.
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
  Use the actual public published app address. Private development domains,
  localhost/private addresses, non-HTTPS URLs and credential-bearing URLs are
  rejected; there is no automatic development-preview fallback.
- `MUSIC_ROOM_INTERNAL_URL`: optional local service origin; defaults to
  `http://127.0.0.1:22874`. Only loopback HTTP endpoints are accepted.
- The managed music service supplies `PORT=22874` and `BASE_PATH=/music-room/`.

Keep the existing Onichan development poller and its production poller mutually
exclusive. The Music Room service itself has **no poller to conflict with them**.
When the published bot is active, development-only `BOT_DISABLE_POLLING=1`
keeps the workspace web panel available without another Telegram poller.
Publish the updated project before expecting new music commands and routes on
the published bot; restarting development does not update the published build.

Music replies reuse Onichan's verified custom emoji IDs and native blue/green
button styles. Telegram may require the bot owner's Premium subscription or
eligible bot ownership for custom emoji. An explicit custom-emoji capability
error retries with standard emoji while keeping functioning coloured buttons.
Unrelated Telegram or HTML errors are not hidden.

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
buttons, command dispatch, shared state, permissions, Main Mini App auth and
legacy private Web App auth. Node tests also verify launch-query/fragment
parsing and the root entry's preservation of signed data. Isolated canvas
control fixtures are copies of the actual frontend component with local props,
not authenticated sessions or a production login bypass.
They never poll or modify a real Telegram group.
