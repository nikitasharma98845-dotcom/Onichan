---
name: OpenAPI payload schemas
description: Named API payloads and safe shared-object inheritance in the paired client/Zod generators.
---

Use named component schemas for API object payloads, referencing them from request and response bodies instead of defining anonymous inline objects.

**Why:** The paired code-generation outputs can assign the same exported body-type name to an inline request in both the generated Zod module and its generated types barrel, causing a duplicate-export TypeScript error.

**How to apply:** Define the payload once under components.schemas and use a reference at the endpoint. Regenerate both libraries. Fix the source contract rather than editing generated exports.

When extending a shared request-identity object with `allOf`, do not seal the base with `additionalProperties: false`.

**Why:** That restriction applies to the base in isolation and forbids fields introduced by the extending schema. The resulting contract rejects legitimate requests even if the server's inherited model accepts them.

**How to apply:** Keep the reusable base extensible. Apply strict validation to the actual server request model, and only seal the composed schema with a mechanism both generators support.
