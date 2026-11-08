---
name: Music Room async UI test timing
description: Timing note for deferred requests in the Music Room component harness.
---

When a deferred search resolves and its handler immediately starts a second async request, flush an event-loop turn before asserting that the second request was sent. A single resolved-promise microtask may run too early.

**Why:** The component handler awaits the search result before invoking the queue request, so the harness assertion can precede that continuation even after the deferred is resolved.

**How to apply:** In tests with chained deferred UI requests, use a macrotask flush before checking side effects; then resolve the subsequent request and await the handler.
