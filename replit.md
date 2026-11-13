# Onichan Bot

Telegram bot (`bot_src/bot.py`, ~120 modules) with a Flask web panel, plus a pnpm workspace (API server, React web panel shell, canvas sandbox).

## Run & Operate

### Bot (Python 3.14)
- `bash scripts/run-bot.sh` — start the bot on the workspace-local CPython 3.14 (this is what the `Onichan Bot` workflow and the production run command execute). The first log line prints the interpreter version.
- `bash scripts/setup-python314.sh` — (re)provision the toolchain: downloads pinned CPython 3.14 into `.python/`, syncs `.venv/` from `uv.lock`, precompiles bytecode, and provisions integrity-pinned slim Hermes source at `runtime/hermes/`. Idempotent; runs from the post-merge script and production build.
- `scripts/uv314.sh add <pkg>` / `remove <pkg>` / `lock` — manage Python dependencies. **Do not use the Replit Packages pane or plain `uv add`/`pip install` for the bot**: they target Replit's 3.11 environment (`.pythonlibs`), which the bot does not use.
- `scripts/uv314.sh run python -c "..."` — run anything inside the 3.14 venv.
- Dev workflow polls Telegram only while the deployment is paused; keep the poller and deployment mutually exclusive. The dev workflow sets `BOT_DROP_PENDING_UPDATES=0` so restarts preserve queued updates; production retains its existing drop-on-start default.
- `/vps` is restricted to the exact owner in private chats and is for the owner's authorized VPS list only. It checks at most 100 host/port targets per upload, skips private/reserved addresses by default, and only reports hosts that return an SSH protocol banner. It may parse `host:port:username:password` rows but does not authenticate or return credentials; trusted host-key verification is required before password checks.
- Required env: `BOT_TOKEN`, `OWNER_ID`, `SESSION_SECRET`; optional per-feature keys (see `bot_src/modules/*`).
- Music Room commands belong in the **existing Onichan bot**, as requested by the owner; do not create a separate music bot/poller. `/rsong`, `/rplay`, `/rpause`, `/rresume`, `/rskip`, `/rlisteners`, `/rend` are registered through `modules/music_room_bridge.py`. The music web service owns the shared room state and uses `BOT_TOKEN` for Bot API calls only, never `getUpdates`. The old `MUSIC_ROOM_BOT_TOKEN` is unused.
- Music **Join** must open the room directly, not the bot's Start flow. Use the existing bot's Main Mini App with namespaced `startapp=music_<opaque-room-id>`. The namespace keeps other Main Mini App payloads and the normal homepage working. The root Flask entry forwards only music parameters and preserves Telegram's signed fragment; the music service normalizes the namespace after verifying initData. Old private `/start mr_<room>` links remain compatibility-only.
- `MUSIC_ROOM_PUBLIC_URL` must explicitly contain the verified public published HTTPS player address. Never default Telegram-facing URLs to a private `.replit.dev` preview. The Main Mini App's BotFather URL must also use the public project address; `has_main_web_app=True` proves it exists, not that its configured URL is correct. That BotFather setting cannot be read or changed through the Bot API. Group membership and host/admin checks stay mandatory; URL references never authorize access. Only music commands are accepted on the signed, freshness/replay-protected internal bridge.
- Development polling is paused with development-only `BOT_DISABLE_POLLING=1` while the published bot runs. The `Onichan Bot` workflow must honor that flag rather than forcibly unsetting it. Only re-enable development polling when the published poller has been paused.
- Music player requests use correlated acknowledgements, distinct queue-entry identities and playback-instance identities. Preserve these when changing controls or reconnect behavior; a socket write or a video ID alone is not enough to prove an addition or identify an ended event.
- New Music Room requests let a listener choose Video (the visible YouTube player) or Audio (a directly linked public HTTPS audio file). Direct-audio submissions require share consent, public-DNS/file URL validation, finite browser-readable duration <=4 hours, and the same add rate/queue/member controls; clients load audio from that external host directly. Never extract YouTube audio or move playback to voice chats/native Telegram audio. The Mini App cannot guarantee that Telegram/OS permits audio to continue after it is minimized.
- Spotify in Music Room is consented personal **playlist metadata transfer** to independently selected YouTube recordings, never shared Spotify audio. Use user/room-scoped server-side PKCE sessions, keep group/host authorization separate, preserve provider and queue limits, and report missing `SPOTIFY_CLIENT_ID`/Spotify quota approval honestly. No client secret is required. See `artifacts/music-room/README.md` for setup and restrictions.
- `/agent` uses genuine Nous Hermes with managed Anthropic `claude-sonnet-5`, restricted to the exact `OWNER_ID` in private or group chats. Per-chat history is isolated; in groups, only replies to the bot's own messages continue the conversation, and all responses are visible to group members. It understands JPEG/PNG/WebP photos and provides review-only source/ZIP downloads through natural requests or `/agent_code <task>`. No generated output is executed or used for project edits.
- Hermes runs in a clean temporary subprocess with zero tools, no plugins/MCP/default context, no persisted sessions/trajectories, no payload logs, and fail-closed tool dispatch. Never replace it with a silently relabeled direct-Claude fallback or expose other bot features/credentials. Do not start a second Hermes Telegram gateway.
- `/agent_reset` and `/agent_exit` cancel outstanding work and clear bounded RAM-only text/image history; exit also stops capture. Active-session text and unsupported media stop propagation, not just valid images. The runtime is provisioned from a checksum-pinned official archive; keep old Hermes installs/caches excluded and the new `runtime/hermes/` included in publishing.

### Node workspace
- `pnpm --filter @workspace/api-server run dev` — run the API server (port 8080)
- `pnpm run typecheck` — full typecheck across all packages
- `pnpm run build` — typecheck + build all packages
- `pnpm --filter @workspace/db run push` — push DB schema changes (dev only)

## Stack

- Bot: CPython 3.14.7 (python-build-standalone, pinned in `scripts/python314-env.sh`), python-telegram-bot 22, Flask + waitress panel, uv-managed deps (`pyproject.toml` + `uv.lock`)
- pnpm workspaces, Node.js 24, TypeScript 5.9; API: Express 5; DB: PostgreSQL + Drizzle ORM

## Where things live

- `bot_main.py` → entrypoint; runs `bot_src/bot.py`. `bot_src/keep_alive.py` is the Flask panel; `bot_src/modules/` holds features.
- `scripts/python314-env.sh` — single source of truth for the 3.14 toolchain (version pin, sha256, paths, env sanitising). `setup-python314.sh`, `run-bot.sh`, `uv314.sh` all source it.
- `artifacts/onichan-web/.replit-artifact/artifact.toml` — production build (`scripts/setup-python314.sh`) and run (`scripts/run-bot.sh`) commands for the bot. `.replit` `[deployment]` holds no run command.
- `scripts/post-merge.sh` — pnpm install, db push, then the Python setup script (post-merge timeout is 10 min to allow a cold toolchain rebuild).

## Architecture decisions

- Replit has no Python 3.14 module, so the interpreter lives inside the workspace (`.python/`, gitignored, ~110 MB) and ships with the Reserved VM snapshot. The `python-3.11` module stays in `.replit` because it provides `uv`, gcc and the shared C libraries.
- The venv is `.venv`, not `.pythonlibs`: Replit's python module rewrites `.pythonlibs/bin/python*` and script shebangs back to 3.11 on boot / `.replit` changes, which silently downgraded a 3.14 venv placed there.
- `coincurve` is a direct dependency pinned to a git commit (`[tool.uv.sources]`) because 21.0.0 on PyPI does not build on 3.14; drop the pin once 22.0.0 is released.
- `scripts/python314-env.sh` exports `CC=gcc`: the standalone interpreter advertises `clang`, which Replit does not ship, and several deps (tgcrypto, crc16, coincurve) build from source.

## Gotchas

- Never start 3.14 with Replit's 3.11 env intact (`PYTHONPATH`, `PYTHONUSERBASE`, `REPLIT_PYTHONPATH`, `UV_PROJECT_ENVIRONMENT`); always go through the scripts.
- `import pyrogram` must stay lazy inside a running event loop (it raises "no current event loop" at import on 3.14); `modules/pyro_uploader.py` already does this.
- On 3.14 `asyncio.get_event_loop()` raises outside a running loop; use `get_running_loop()` in coroutines and pass the bot loop explicitly to threads (see `gate_monitor.py` / `hibp_watcher.py`).
- `bot_src/modules/freaky/*` has 10 modules with pre-existing broken imports (`get_bypass_headers`, `curl_compat` no longer exist); they are only imported lazily, unrelated to the 3.14 move.
- Changing `pyproject.toml` by hand requires `scripts/uv314.sh lock`; the setup script uses `uv sync --locked` and fails loudly on a stale lock.

## Pointers

- See the `pnpm-workspace` skill for workspace structure, TypeScript setup, and package details
