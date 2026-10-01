# Onichan Bot

Onichan is a Telegram bot with a Flask-based web panel. This repository also
contains the API server and component-preview workspace used by the project.

## Project components

- **Telegram bot:** Python application in `bot_src/`, started through
  `bot_main.py`.
- **Web panel:** Flask application in `bot_src/keep_alive.py`.
- **API server:** TypeScript/Express service in `artifacts/api-server/`.
- **Component preview:** Vite-based UI sandbox in `artifacts/mockup-sandbox/`.

## Requirements

The bot setup scripts currently target **64-bit Linux**. They use:

- CPython 3.14, provisioned by the setup script
- `uv`, `curl`, `tar`, `sha256sum`, and a C compiler (`gcc`/`g++`)
- Node.js 24 and pnpm for the JavaScript workspace

On Replit, the configured Python module supplies `uv` and the native build
tools required by the bot dependencies.

## Getting started

Clone the repository, then provision the bot's Python runtime and dependencies:

```bash
bash scripts/setup-python314.sh
```

Configure the required runtime variables through your environment or the
platform's secret manager:

| Variable | Purpose |
| --- | --- |
| `BOT_TOKEN` | Telegram bot token |
| `OWNER_ID` | Telegram user ID of the bot owner |
| `SESSION_SECRET` | Secret used by web-panel sessions |

Some optional features may require additional environment variables. Configure
those through a secret manager; do not commit credentials or `.env` files.

Start the bot and web panel:

```bash
bash scripts/run-bot.sh
```

The startup log prints the Python version. Set `PORT` to choose the web-panel
port. For development with the configured Replit workflow, keep
`BOT_DISABLE_POLLING=1` so the development instance does not compete with the
published bot for Telegram updates.

## Python dependencies

### Owner-only Hermes photo and code assistant

In a private Telegram chat, the configured `OWNER_ID` can use:

- `/agent` — open a session, or `/agent <question>` to ask immediately.
- Send a photo or JPEG/PNG/WebP image document to describe it or read visible
  text. Add a caption to ask a specific question. Text follow-ups can refer to
  recent images.
- Ask naturally for code, or use `/agent_code <task>`, to receive an explained
  source-file download or a small ZIP. An image caption can also begin with
  `/agent_code <task>`. After sending an image, `/agent_code` asks for code
  based on the recent image/request, or asks for clarification if needed.
- `/agent_reset` — clear text/image context and discard outstanding work.
- `/agent_exit` — also end agent capture. Other bot commands remain separate.

**Generated code is for review only.** It is never executed, imported, rendered,
installed, or used to edit this project. Hermes has zero tools: no shell,
filesystem tools, browser, scheduling, delegation, connectors, or MCP. It does
not use a second Telegram gateway. Unsafe or unclear code requests may return
an explanation without a download.

Uploads are limited to 5 MiB and 20 million decoded pixels; animations and
malformed images are rejected. Images are metadata-free, resized JPEGs for
model input. RAM-only history retains at most 20 messages, 60,000 text characters,
and two recent images; oldest complete turns are dropped when limits are reached.
No conversations, images, or generated code are written to Hermes databases,
logs, or download files. Reset, exit, and shutdown clear that history.

Code bundles contain at most eight safe UTF-8 source/text files, with per-file
and total byte limits. Invalid, oversized, truncated, or unsafe generated
bundles fail explicitly rather than silently producing a partial download.
There is one request at a time, a 150-second overall runtime timeout, bounded
retries, and no fallback falsely labeled as Hermes.

The official Nous Hermes source is pinned by commit, archive checksum, and
source manifest. `scripts/setup-hermes-runtime.py` reproducibly builds
`runtime/hermes/` as part of `scripts/setup-python314.sh`; startup verifies the
source again. The managed Anthropic integration must be available to the bot's
runtime. Hermes uses its native Anthropic/image conversation path with the
existing `claude-sonnet-5` model, in a clean temporary worker process.

The old `.hermes-agent` and `.hermes-home` directories remain untouched and
excluded from publishing. Only the slim generated runtime and locked project
dependencies are included. Publishing is a separate user action; the final
image size and production Telegram delivery can only be confirmed after it.

The Python dependencies are declared in `pyproject.toml` and locked in
`uv.lock`. Use the wrapper so commands target the project's Python 3.14
environment:

```bash
scripts/uv314.sh add <package>
scripts/uv314.sh remove <package>
scripts/uv314.sh run python -c "import sys; print(sys.version)"
```

After changing dependency declarations, update the lockfile with:

```bash
scripts/uv314.sh lock
```

The runtime and virtual environment are created locally under `.python/` and
`.venv/`; they are not committed to Git.

## JavaScript workspace

Install workspace dependencies:

```bash
pnpm install --frozen-lockfile
```

Useful checks:

```bash
pnpm run typecheck
pnpm run build
```

Start an individual service:

```bash
pnpm --filter @workspace/api-server run dev
pnpm --filter @workspace/onichan-web run dev
pnpm --filter @workspace/mockup-sandbox run dev
```

## Repository layout

```text
artifacts/
  api-server/       Express API
  mockup-sandbox/   Component preview workspace
  onichan-web/      Web-panel artifact configuration
bot_src/            Telegram bot, web panel, and bot modules
scripts/            Python setup, launch, and dependency helpers
pyproject.toml      Python dependency declarations
uv.lock             Locked Python dependency graph
```

## Security and deployment

Never commit bot tokens, session secrets, API keys, private keys, or user data.
Use your hosting platform's secret-management feature to configure runtime
credentials. Keep a development bot instance's Telegram polling disabled when
the published instance uses the same bot token.

Deployment commands and service settings are defined in the artifact
configuration under `artifacts/`.

## License

This repository does not currently include a `LICENSE` file. Add one before
redistributing the project or relying on a specific open-source license.