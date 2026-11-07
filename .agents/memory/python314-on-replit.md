---
name: Standalone Python runtime
description: Interpreter acquisition, package-environment targeting and NixOS trust-store quirks.
---

Do not assume the bundled uv can install the newest standalone Python from an arbitrary release URL.

**Why:** The runtime catalog and download-request parser can lag behind the requested Python version, even when that interpreter itself runs correctly here.

**How to apply:** For a release absent from uv's supported catalog, obtain the official standalone archive with a pinned checksum and verify it before extraction. Keep dependency resolution and environment synchronization in uv; interpreter acquisition is a separate concern.

Matching the Python version does not prove a package installer targeted the environment used by the running services.

**Why:** The general package installer selected Python 3.14 correctly but installed into a separate `.pythonlibs` environment; this project's services still used `.venv` and could not import the newly installed packages.

**How to apply:** Check imports with the actual service interpreter, then synchronize its environment from the updated lockfile using the project's runtime wrapper. Do not create another environment or switch existing services merely to match the installer's choice. Keep any unused duplicate environment out of published images.

Standalone CPython's compiled-in OpenSSL CA location may not exist on NixOS, even when the interpreter and dependency synchronization work.

**Why:** A verified standalone interpreter successfully ran the bot, but its stdlib HTTPS downloader failed certificate verification because it could not find a trust store.

**How to apply:** Give stdlib HTTPS clients a valid, explicitly selected CA bundle, while preserving certificate and hostname verification. Do not solve missing CA paths by disabling TLS checks.

The sandbox's system trust bundle can include required outbound-proxy roots that are absent from a standalone public CA bundle. For proxied development-URL checks, prefer the existing system bundle rather than replacing it with a public-only bundle.

An isolated Python child ignores Python-specific environment configuration, including bytecode-write suppression.

**Why:** Trusted native-runtime probes using isolated mode created executable bytecode caches despite an environment setting intended to prevent them, invalidating the authenticated source tree.

**How to apply:** Use explicit interpreter flags for isolated probes and imports that must not alter verified source. Keep integrity checks strict: cached bytecode is executable, not harmless metadata to ignore.