---
name: Cancellation privacy
description: Why consuming a cancelled shielded task's exception can still expose private API payloads on Python 3.14.
---

Do not assume catching an inner task's exception after cancellation prevents raw asyncio error logging.

**Why:** Python 3.14 reported an exception in a shielded future to the event loop even though the handler subsequently awaited the inner task and consumed that exception. Real API exceptions may contain private request bodies or credential-bearing URLs.

**How to apply:** For private API and message-delivery work, keep cancellation cleanup and exception forwarding content-safe. Verify that the event-loop exception handler receives no raw exception when cancellation races with an API failure; checking the caller's catch block alone is insufficient.