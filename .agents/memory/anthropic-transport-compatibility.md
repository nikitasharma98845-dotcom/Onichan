---
name: Anthropic transport compatibility
description: Why native-agent adapters need real SDK construction checks even when their mocked wiring tests pass.
---

Do not assume the project's generic HTTPX timeout/client objects are accepted by the installed Anthropic SDK.

**Why:** The SDK used its newer httpx2 transport, while the native Hermes adapter supplied an httpx timeout object. The APIs looked compatible, but construction failed before any provider request. A fake agent constructor did not expose that mismatch.

**How to apply:** Verify the installed SDK's transport boundary before changing dependencies. Prefer SDK-compatible types or primitive settings, and test the genuine native agent/client construction with a mocked network response rather than only mocking the agent itself.