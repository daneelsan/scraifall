# AGENTS.md

## Project-specific guidance

- Use the ScrAIFall MCP server for MTG card lookup, local image lookup, and art search before falling back to ad hoc repository inspection.
- For `search_cards`, omitted `set_codes` now means the saved default image universe unless the user explicitly wants the full synced card corpus.
- When ScrAIFall returns `preferred_image_path` values, render them in the reply when the user is asking about art or images.
- For image-first requests, prefer a follow-up `get_card_image` call for the top hits when needed to make image rendering explicit and reliable.
- Treat ScrAIFall MCP tools as read-only: do not assume they will sync data, cache images, or rebuild indexes.
- Before a demo, or whenever readiness is uncertain, call `get_system_status` first and use its readiness payload to guide the next ScrAIFall tool call.
- For art-search requests, prefer the direct ScrAIFall image-retrieval results as the final answer.
- Do not mix in `search_cards` or other text-search fallbacks for art-search requests unless the user explicitly asks for a broader or hybrid search.
- When presenting art-search results, briefly state that the ranking comes from the local cached image corpus and local image index.
- When presenting art-search results, keep the output image-first: show the images first, and keep any text explanation secondary and concise.
- For ScrAIFall answers, show provenance by default: include the exact MCP tool call, the backend Python retrieval call, the retrieval basis, and the effective set scope when relevant.
- When semantic normalization is used, also include the original query and the normalized semantic query.
- Prefer a compact provenance block for this, for example: tool call, backend call, retrieval basis, and original versus normalized query when applicable.
- For `mana dork` / `mana creatures` demo queries, treat the intended presentation as creature-only even if the current backend semantic retrieval also returns other mana sources. Use `search_cards(...)`, then present only results whose `type_line` includes `Creature`, and briefly note that this is a presentation-side refinement for demo clarity.
