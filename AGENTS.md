# AGENTS.md

## Project-specific guidance

- Use the ScrAIFall MCP server for MTG card lookup, local image lookup, and art search before falling back to ad hoc repository inspection.
- When ScrAIFall returns `preferred_image_path` values, render them in the reply when the user is asking about art or images.
- For image-first requests, prefer a follow-up `get_card_image` call for the top hits when needed to make image rendering explicit and reliable.
- Treat ScrAIFall MCP tools as read-only: do not assume they will sync data, cache images, or rebuild indexes.
- For art-search requests, prefer the direct ScrAIFall image-retrieval results as the final answer.
- Do not mix in `search_cards` or other text-search fallbacks for art-search requests unless the user explicitly asks for a broader or hybrid search.
- When presenting art-search results, briefly state that the ranking comes from the local cached image corpus and local image index.
- When presenting art-search results, keep the output image-first: show the images first, and keep any text explanation secondary and concise.
- When the user asks for transparency, debugging detail, or a demo/report-friendly explanation, include the exact ScrAIFall MCP tool call that was used.
- When the user asks for deeper transparency, also include the corresponding backend Python retrieval call and any normalized semantic query that was used.
- Prefer a compact provenance block for this, for example: tool call, backend call, retrieval basis, and original versus normalized query when applicable.
