# Skill Vault Copilot Instructions

Use the Skill Vault as a choose-then-fetch system.

Workflow:

1. Call `skillvault_search_only` with the user task.
2. Read only the returned compact summaries.
3. Pick the single best `target`.
4. Call `skillvault_fetch` with that `target`.
5. Fetch more only if the first result is clearly insufficient.

Rules:

- Do not dump many full skills into context.
- Prefer one precise section over several full docs.
- Use `skillvault_list` only for explicit browsing or filtering.
- Use `skillvault_learn` only for reusable local knowledge.
