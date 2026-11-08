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

## Player and queue controls

- Each new request asks whether to use **Video** or **Audio**; this changes only
  that listener's request form, not the currently playing track or anyone else's
  playback. Video requests use the official YouTube embed and can search or
  queue YouTube recordings as before.
- **Audio requests** take a direct public HTTPS MP3, M4A, AAC, OGG, OPUS or WAV
  link, a title and the listener's permission to share it with the room. Links
  to YouTube and Spotify are not extracted or converted. The room measures
  finite browser-readable duration and limits tracks to four hours.
- Audio links are loaded by each listener's own Mini App directly from the
  selected host. The server validates HTTPS and public DNS addresses but does
  not download, extract or proxy audio. The host sees connections from
  listeners; users should only share audio they have permission to use.
- Direct audio shares the room's queue, seek clock and host/admin transport.
  Local device volume and autoplay permission remain per-listener. The
  embedded Mini App does not guarantee continued playback when Telegram or
  the operating system suspends it in the background.
- Host/admin: previous/restart, play/pause/resume, next, seek, shuffle, and
  repeat off / queue / one. Previous restarts after **more than three seconds**;
  otherwise it revisits retained history. At the first song it restarts;
  from an idle finished set it returns to the last song.
- Previous/next preserve a paused room. **Play now** on an upcoming entry
  explicitly starts that recording. Repeat-one applies to natural completion,
  not manual next. Unavailable recordings are removed instead of looping.
- The full upcoming queue is visible. Hosts/admins can play an entry now,
  move it next, reorder it, remove it, or confirm clearing upcoming songs.
  Clearing never stops/restarts the current song.
- Up to 50 entries are retained, including history, current and upcoming.
  New requests reclaim the oldest played history when necessary. Repeat-all
  cycles the retained set; it cannot recover history already reclaimed.
  Shuffle affects upcoming order, never the current song; turning it off
  restores the pre-shuffle order of remaining entries.
- Duplicate videos have distinct queue-entry identities. Playback attempts
  have separate identities, so stale end/error events cannot advance a later
  occurrence or a repeated song.
- Volume and mute are local. The last nonzero volume is restored when unmuting,
  including after reload. Each device still needs its own audio gesture.
  Some iOS webviews use hardware volume instead of software player volume.
- Keyboard (outside inputs/buttons/dialogs): Space/K play/pause, P previous,
  N next, arrows seek 10 seconds, S shuffle, R repeat, M local mute.
- Search results show **Sending**, **Queued**, or **Retry** using server
  confirmations. A lost connection/confirmation can retry the same request
  without adding twice. Clearing/replacing a search ignores late responses.
- The official visible YouTube player reports autoplay blocking, buffering,
  unavailable videos and loader/device failures. **Start audio** and
  **Retry player** act on this device only. The embedded provider still
  controls ads, regional availability and background playback restrictions;
  no offline/background guarantees, downloads, equalizer or crossfade are
  provided.

## Spotify playlist metadata transfers

**Bring a playlist** imports selected personal playlist **metadata**, then
finds independent YouTube recordings. It never streams, downloads or
rebroadcasts Spotify audio and does not read Liked Songs or saved albums.

1. Connect **your own** Spotify account for this Telegram user and room.
2. Give explicit permission to read the selected playlist's metadata.
3. Paste a standard `https://open.spotify.com/playlist/<id>` link (or
   `spotify:playlist:<id>`). Redirecting short links and arbitrary URLs are
   deliberately rejected.
4. Privately preview songs and load additional 50-item pages. Null, removed,
   local, restricted and episode items show explicit unsupported reasons.
   Playlist changes require a fresh preview rather than merging inconsistent
   pages. The preview safety limit is 10,000 items, with an explicit error
   instead of silent truncation.
5. Select up to 50 songs per transfer batch. Background matching shares the
   existing ten-searches/member/minute limit. Suggested recordings are
   conservative suggestions, **not a guarantee of identical audio**. Uncertain
   matches need an explicit recording choice; missing matches are not queued.
6. Review the actual YouTube title/duration/link for each choice, then confirm
   **Share selected song information in this room**. Only those choices enter
   the shared queue. Spotify attribution links remain on imported entries.
7. Progress reports matching, waiting, queued entries and partial failures.
   Additions share the existing three-additions/member/minute and 50-entry
   capacity limits. Stop cancels remaining work; committed songs remain.
   Retry the same job after a failure/cancellation to avoid duplicate additions.

### Owner setup (external prerequisite)

There is no preconnected Spotify integration in this workspace. Configure an
official [Spotify developer app](https://developer.spotify.com/dashboard).
Use the **verified published public origin**, not a private Replit preview.
Add this exact callback route to the app's redirect allowlist:

```
https://<your-verified-published-domain>/api/music-room/spotify/callback
```

The signed-in panel shows the exact address derived from
`MUSIC_ROOM_PUBLIC_URL`. Set nonsecret **`SPOTIFY_CLIENT_ID`** in the project
environment settings. Authorization Code with PKCE is used; **no Spotify
client secret or creator-wide access token is required**. Optionally set
`SPOTIFY_QUOTA_MODE=development` or `extended` only after checking the actual
app's quota/access in Spotify. The default is honestly `unverified`.
Publish the new routes before using their public callback.

As checked against Spotify's official docs on 2026-11-08:

- New Development Mode apps normally allow **five authorized users** and
  require the **app owner's active Premium** subscription. Existing access
  may be grandfathered; Extended Quota apps have different access.
- Authorize members through the app's Spotify User Management settings.
  Do not infer wider access from successful authorization of the owner.
- Playlist items are restricted to playlists the connected user **owns or
  collaborates on**. Following someone else's public playlist is not enough
  in the current Development Mode API.
- Wider availability requires Spotify approval, not code that bypasses quotas.
- Metadata uses the current `/playlists/{id}/items` endpoint and `item` fields;
  older `track` responses remain readable for compatible quota modes.
- [Developer Policy III.9](https://developer.spotify.com/policy) permits personal
  playlist-data transfer. No Spotify content is sent to AI models.

OAuth state, PKCE verifier, one-use external-browser launch and HttpOnly
SameSite cookie protect the connection. The callback consumes its code/state,
strips them before the result page, and rechecks Telegram group membership.
Access tokens stay server-side in bounded memory and expire within one hour.
No refresh token is retained. Tokens and signed Telegram identity are never
placed in player URLs, logs or browser storage. Disconnect forgets this
member/room's tokens, previews and jobs; it does not remove songs already
shared. Previews expire after 30 minutes, jobs within one hour, and restarts
forget all authorization. Spotify authorization never grants host/admin powers.

Missing setup, account/ownership denial, expired authorization, provider 429,
changed playlists and queue-full conditions are explicit. The app remains a
working YouTube music room without Spotify configuration.

### WebSocket request contract

After the signed `join`, the first state includes the verified `viewer`.
Until that snapshot arrives (and during reconnect), remote actions are disabled.
`state` includes `playback_id`, `has_previous`, `shuffle`, `repeat` and every
pending queue entry. Each queued `Track` has its own `entry_id`.

`add`, `control` and `queue` requests include a unique `request_id`. Responses
are `{type:"ack", request_id, ok, message, entry_id?}`; a socket write is not
acceptance. Successful receipts are retained per room/member (bounded to 256),
and concurrent retries share the same pending operation. Reuse the same ID
and payload on uncertain retry. Definitive failures are retryable, not cached
as successful. Playback controls include the current `playback_id`;
queue edits include the current `version` and entry identity. `clear`
additionally requires `confirm:true`. `ended` / `embed_error` include the
captured `playback_id` and `entry_id`, not a new identity taken from later state.
Add/matching work does not hold up the socket's ping or playback-control loop.
Every relevant action checks membership again; controls/queue edits also
check current host/admin rights.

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

Additional regression tests exercise repeat/history/shuffle, duplicate-entry
identity, stale playback events, full-queue editing, correlated WebSocket
receipts and search concurrency. Spotify tests use **synthetic provider
responses**, not a real account: OAuth/PKCE/state/cookies, token isolation and
expiry, strict URLs, pagination, unsupported items, consent, private-session
ownership, uncertain matching, rate limits, cancellation and retry-safe partial
imports are covered. A mocked provider pass does not prove real Spotify app
approval, native Telegram audio/background behavior, or real regional playback.

The isolated full-control browser fixture copies real source files with
`node artifacts/music-room/scripts/sync-player-fixture.mjs`. Its synthetic
provider hooks and fake YouTube SDK live only in the separate mockup sandbox;
they are never imported by the Music Room app. It covers mobile/desktop UI,
late search responses, rejected/confirmed additions, queue confirmation,
autoplay/error recovery and multi-poll partial import/retry states. Refresh
these copies after changing a component before using the fixture again.
