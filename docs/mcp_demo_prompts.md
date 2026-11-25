# ScrAIFall MCP Demo Prompts

This document is the official course-demo prompt set for the local ScrAIFall MCP server.
It is written for Codex chat demos, not for the web UI.

## Demo goals

The MCP demo should make four things clear:

1. ScrAIFall can do literal MTG text retrieval locally.
2. ScrAIFall can do semantic MTG concept retrieval locally.
3. ScrAIFall can do semantic art retrieval over a cached local image corpus.
4. ScrAIFall can explain how each result was produced.

For the demo flow, show provenance by default:

- MCP tool call
- backend Python call
- retrieval basis
- original query
- normalized query when applicable
- active image universe / set scope when relevant

## Recommended live order

1. `get_system_status`
2. one literal text example
3. one semantic text example
4. one semantic image example
5. optional image-to-image example

---

## 0. Readiness check

### Prompt

```text
Use ScrAIFall to show the current local demo readiness status.
```

### Intent

Confirm that SQLite, the text index, and the image universe/index are ready before the live demo.

### Expected tool path

- `get_system_status`

### Expected answer shape

- compact readiness summary
- whether semantic text search is ready
- whether art search is ready
- active default image universe

### Failure mode demonstrated

- missing SQLite
- missing semantic index
- missing image universe
- missing image index

---

## 1. Literal text search demos

### Prompt A

```text
Use ScrAIFall to find cards whose Oracle text contains "destroy target creature".
```

### Prompt B

```text
Use ScrAIFall to find cards named lightning bolt.
```

### Prompt C

```text
Use ScrAIFall to find cards in DOM whose Oracle text contains "draw a card".
```

### Intent

Show that literal lexical retrieval works over the local synced card corpus.

### Expected tool path

- `search_cards(name=...)` or `search_cards(oracle=...)`
- omitted `set_codes` now means the saved image universe unless `all_sets=True` is passed explicitly

### Expected answer shape

- ranked text list
- concise card metadata
- provenance block

### Useful limitation to mention

Literal Oracle search matches literal wording; it is not concept-level retrieval.

---

## 2. Semantic text search demos

### Prompt A

```text
Use ScrAIFall to find cards that work like board wipes.
```

### Prompt B

```text
Use ScrAIFall to find good mana dorks, and include the exact ScrAIFall query/tool call used.
```

### Prompt C

```text
Use ScrAIFall to find blink creatures in white and blue.
```

### Prompt D

```text
Use ScrAIFall to find white board wipes with mana value 5 or less, and include the exact ScrAIFall query/tool call used.
```

### Intent

Show semantic text retrieval and, when enabled, MTG-lingo normalization.

### Expected tool path

- `search_cards(semantic=..., normalize_mtg_lingo=True)`
- optionally with structured filters such as `colors=["W"]` and `mana_value_max=5`
- omitted `set_codes` now means the saved image universe unless `all_sets=True` is passed explicitly

### Expected answer shape

- ranked text list
- semantic labeling
- provenance block including original and normalized query when lingo normalization applies

### Useful limitation to mention

Semantic text search depends on the local text index and can still produce approximate or partially relevant matches.
Printed `colors` and `color_identity` are different filters, so demos should use the one that matches the question.

---

## 3. Semantic image search demos

### Prompt A

```text
Use ScrAIFall to find 6 cards with cats in the art, then render the cached images.
```

### Prompt B

```text
Use ScrAIFall to find cards that have fire in the art, then call get_card_image for the top 6 and render those cached images.
```

### Prompt C

```text
Use ScrAIFall to find cards with stormy sea art in the saved default image universe.
```

### Intent

Show text-to-art retrieval over the local cached image corpus.

### Expected tool path

- `search_art(...)`
- optional follow-up `get_card_image(...)` for the top hits

### Expected answer shape

- image-first output
- concise captions only
- provenance block showing the active image universe

### Useful limitation to mention

Art search only works over the local cached image universe; it does not search all remote Scryfall images on demand.

---

## 4. Image-to-image demos

### Prompt A

```text
Use ScrAIFall to find similar art from /absolute/path/to/reference.jpg and render the best 6 cached images.
```

### Prompt B

```text
Use ScrAIFall to find similar art from /absolute/path/to/reference.png in the saved default image universe.
```

### Prompt C

```text
Use ScrAIFall to compare this reference image against the local art corpus and explain why the top results match.
```

### Intent

Show local reference-image search against the cached `art_crop` index.

### Expected tool path

- `find_similar_art_from_path(...)`
- optional follow-up `get_card_image(...)`

### Expected answer shape

- image-first output
- brief explanation of visual similarity
- provenance block with the reference path and image universe

### Useful limitation to mention

Reference-image search supports demo-friendly local `JPEG` and `PNG` inputs only.

---

## 5. Graceful-failure demos

### Missing cached image

```text
Use ScrAIFall to find the first 6 cards whose Oracle text contains "destroy target creature", then show their cached images if present.
```

Expected behavior:

- textual matches are returned
- if some cards lack cached images, the answer says so explicitly instead of pretending an image exists

### Missing or stale semantic index

```text
Use ScrAIFall to find cards that work like board wipes.
```

Expected behavior:

- `search_cards(semantic=...)` blocks cleanly
- the answer explains that semantic search is not ready locally

### Missing image universe or image index

```text
Use ScrAIFall to find cards with cats in the art.
```

Expected behavior:

- `search_art(...)` blocks cleanly when the image universe or image index is unavailable
- the answer says the local art corpus/index is not ready rather than silently falling back to text search

### Unsupported reference image format

```text
Use ScrAIFall to find similar art from /absolute/path/to/reference.heic.
```

Expected behavior:

- the answer returns a friendly conversion message
- it asks for `JPEG` or `PNG`
- it does not silently attempt remote conversion or remote image fetching

---

## Presenter notes

- Prefer one clean successful example per mode over many noisy examples.
- For art demos, keep the output image-first and avoid mixing in unrelated text-search fallback.
- If readiness is uncertain, call `get_system_status` again instead of guessing.
- In a course demo, transparency is a feature: show the exact tool call and backend call.
