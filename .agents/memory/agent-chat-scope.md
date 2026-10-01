---
name: Agent chat scope
description: Approved scope of the Telegram agent command versus the installed Hermes runtime.
---

The user approved a tool-free, owner-only, private-chat Claude assistant as the replacement for the missing Telegram agent bridge. Do not silently turn it into a tool-enabled Hermes agent.

**Why:** The approved fix was explicitly limited to text chat without shell, file, or coding tools. Installing Hermes did not imply permission to expose its tools through this command.

**How to apply:** Preserve that scope in future fixes. Treat any request for tool execution as a separate change requiring explicit scope and an appropriate isolation design.