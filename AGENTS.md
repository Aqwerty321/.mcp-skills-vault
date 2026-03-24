# Skill Vault Meta Skill

When a task might benefit from the frontend/design vault, use this workflow:

1. Call `skillvault_search_only` with the user task.
2. Read the short top-k summaries only.
3. Pick the single best `target`.
4. Call `skillvault_fetch` for that `target`.
5. Use additional fetches only if the first result is clearly not enough.

Rules:

- Do not fetch many full docs up front.
- Prefer the smallest useful section over a whole document.
- Use `skillvault_list` only when you need browsing/filtering instead of semantic search.
- Use `skillvault_learn` only for genuinely reusable local knowledge.
