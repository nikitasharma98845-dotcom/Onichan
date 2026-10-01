---
name: Publishing image size
description: Runtime dependencies versus disposable workspace content when packaging the bot.
---

Use explicit publishing exclusions for development-only caches and independent tool installations; do not assume Git ignore rules keep them out of the published image.

**Why:** Publishing completed compilation and dependency installation but exceeded the 8 GiB image limit because large cached files and unused Hermes installations were included.

**How to apply:** Keep the workspace-local Python interpreter, its virtual environment, and Node runtime dependencies in the image. Exclude disposable caches and the unused Hermes runtime without deleting the user's workspace copies. Workspace disk estimates do not include the Nix/base layers, so only a new publish can confirm the final image size.