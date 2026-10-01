---
name: Agent chat scope
description: Approved scope of the Telegram agent command versus the installed Hermes runtime.
---

The user's approved boundary is reviewable output, not actions. Photo understanding and code/automation generation are allowed; a request to generate an automation does not authorize running it or enabling action tools.

**Why:** The user explicitly selected “Generate code for review” rather than execution. Installing a full Hermes runtime does not expand that approval.

**How to apply:** Preserve the review-only boundary in future extensions. Treat execution or automatic project changes as a separate scope decision requiring an explicit request and an appropriate isolation design, not as activation of Hermes defaults.