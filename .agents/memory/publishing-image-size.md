---
name: Publishing image size
description: Runtime dependencies versus disposable workspace content when packaging the bot.
---

Use explicit publishing exclusions for development-only caches and independent tool installations; do not assume Git ignore rules keep them out of the published image.

**Why:** Publishing completed compilation and dependency installation but exceeded the 8 GiB image limit because large cached files and unused Hermes installations were included.

**How to apply:** Keep the workspace-local Python interpreter, its virtual environment, Node runtime dependencies, and any actively used pinned agent source in the image. Exclude disposable caches and unused independent Hermes installations without deleting the user's workspace copies. Do not extend historical Hermes exclusions to a new runtime that the bot actually uses. Workspace disk estimates do not include the Nix/base layers, so only a new publish can confirm the final image size.