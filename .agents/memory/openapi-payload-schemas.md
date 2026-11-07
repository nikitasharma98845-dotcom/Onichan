---
name: OpenAPI payload schemas
description: Avoiding exported type collisions in the paired React-client and Zod code generators.
---

Use named component schemas for API object payloads, referencing them from request and response bodies instead of defining anonymous inline objects.

**Why:** The paired code-generation outputs can assign the same exported body-type name to an inline request in both the generated Zod module and its generated types barrel, causing a duplicate-export TypeScript error.

**How to apply:** Define the payload once under components.schemas and use a reference at the endpoint. Regenerate both libraries. Fix the source contract rather than editing generated exports.
