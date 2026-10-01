---
name: Standalone Python acquisition
description: Why an older uv cannot be trusted to acquire the newest standalone Python release.
---

Do not assume the bundled uv can install the newest standalone Python from an arbitrary release URL.

**Why:** The runtime catalog and download-request parser can lag behind the requested Python version, even when that interpreter itself runs correctly here.

**How to apply:** For a release absent from uv's supported catalog, obtain the official standalone archive with a pinned checksum and verify it before extraction. Keep dependency resolution and environment synchronization in uv; interpreter acquisition is a separate concern.

Standalone CPython's compiled-in OpenSSL CA location may not exist on NixOS, even when the interpreter and dependency synchronization work.

**Why:** A verified standalone interpreter successfully ran the bot, but its stdlib HTTPS downloader failed certificate verification because it could not find a trust store.

**How to apply:** Give stdlib HTTPS clients a valid, explicitly selected CA bundle, while preserving certificate and hostname verification. Do not solve missing CA paths by disabling TLS checks.

An isolated Python child ignores Python-specific environment configuration, including bytecode-write suppression.

**Why:** Trusted native-runtime probes using isolated mode created executable bytecode caches despite an environment setting intended to prevent them, invalidating the authenticated source tree.

**How to apply:** Use explicit interpreter flags for isolated probes and imports that must not alter verified source. Keep integrity checks strict: cached bytecode is executable, not harmless metadata to ignore.