# ScrAIFall

ScrAIFall is a notebook-driven Magic: The Gathering card intelligence project built on Scryfall bulk data. The reusable Python package published inside this repository is still named `mtg-card-intel`, and its import path remains `mtg_card_intel`.

## Relevant links

- [Scryfall API overview](https://scryfall.com/docs/api)
- [Scryfall bulk data documentation](https://scryfall.com/docs/api/bulk-data)
- [Scryfall card objects](https://scryfall.com/docs/api/cards)
- [Scryfall image handling](https://scryfall.com/docs/api/images)
- [Scryfall tag references](https://scryfall.com/docs/api/tags)
- [`docs/architecture.md`](docs/architecture.md)
- [`docs/mcp_server.md`](docs/mcp_server.md)
- [uv documentation](https://docs.astral.sh/uv/)
- [ChromaDB documentation](https://docs.trychroma.com/)
- [Sentence Transformers documentation](https://www.sbert.net/)

## Data usage and attribution

- Scraifall uses Scryfall bulk data and Scryfall-hosted card image URLs as its upstream source.
- Card data and imagery remain subject to Scryfall's API rules and the broader Wizards Fan Content context described in the Scryfall documentation.
- This project should not imply endorsement by Scryfall and should not simply repackage or proxy Scryfall data without adding original value.
- Any UI built on top of this project should not paywall raw Scryfall-derived access.
- Any interface that displays `art_crop` images should also present artist and copyright attribution or show the full card image elsewhere in that interface.
- Local image caching in `data/images/` is for application and research workflows inside this project; caching does not change the underlying usage restrictions.

## What it does

- Syncs canonical card data from Scryfall bulk exports into local SQLite.
- Builds an FTS5 lexical baseline for exact and text search.
- Stores semantic embeddings in persistent ChromaDB.
- Builds a scoped local image corpus for UI rendering and later visual retrieval.
- Exposes reusable Python functions that notebooks call.
- Includes a FastAPI + Jinja web UI for local search and card inspection.

By default, the ingestion pipeline only persists image metadata for the `normal` and `art_crop`
variants. That keeps the SQLite database smaller while preserving the two most useful versions for
inspection and future visual workflows.

## Current demo boundaries

- Text search runs over the full synced SQLite corpus, but art search runs only over the saved or explicitly overridden image universe.
- Art search is offline-first and read-only: the web app never downloads images or builds indexes on demand.
- Uploaded reference images are temporary request-scoped inputs and are not added to the persistent corpus.
- For local image-to-image search, `JPEG` and `PNG` are the supported demo formats; formats such as `.heic` are rejected with a conversion hint.
- Image similarity scores are relative retrieval signals within the active universe, not probabilities or content labels.

## Architecture

For a fuller walkthrough of the whole system, including current local storage sizes for `SQLite`,
`ChromaDB`, raw bulk files, and image cache, see [`docs/architecture.md`](docs/architecture.md).

### High-level components

```mermaid
flowchart LR
    S[Scryfall bulk data\nand image URLs] --> I[ingest.py]
    I --> N[normalize.py]
    N --> DB[(SQLite)]
    N --> IMG[data/images]
    DB --> R[retrieval.py]
    DB --> E[embeddings.py]
    E --> C[(ChromaDB)]
    C --> R
    R --> NB[Notebooks / Python API]
```

### Bulk-sync and indexing flow

```mermaid
flowchart TD
    A[sync_bulk_data] --> B{Local bulk file\nalready exists?}
    B -- yes --> C[Reuse local .jsonl.gz]
    B -- no --> D[Download bulk from Scryfall]
    C --> E[Stream JSONL records]
    D --> E
    E --> F[Normalize cards / faces / images]
    F --> G[Replace SQLite rows]
    G --> H[Rebuild FTS5 index]
    H --> I[Mark semantic index stale]
    I --> J[build_text_index]
    J --> K[Read cards from SQLite]
    K --> L[Create embedding text]
    L --> M[Embed in batches]
    M --> N[Upsert into ChromaDB]
```

### Retrieval flow

```mermaid
flowchart TD
    Q[User query] --> T{Query type}
    T -- name --> N1[Name lookup\nSQLite]
    T -- oracle --> L1[FTS lexical search\nSQLite]
    T -- semantic --> S1[Semantic query\nChromaDB]
    T -- filters only --> F1[Structured filter\nSQLite]
    N1 --> D[Deduplicate by oracle_id\nprefer earliest printing]
    L1 --> D
    S1 --> D
    F1 --> D
    D --> O[CardMatch results]
```

### Local data layout

```mermaid
flowchart LR
    subgraph data/
        RAW[raw/*.jsonl.gz]
        SQLITE[mtg_cards.sqlite3]
        CHROMA[chroma/]
        IMAGES[images/<card_id>/...]
        BENCH[benchmarks/example_queries.json]
        INDEX[text_index_state.json]
    end

    RAW --> SQLITE
    SQLITE --> CHROMA
    SQLITE --> IMAGES
    SQLITE --> INDEX
```

### SQLite tables

```mermaid
erDiagram
    cards ||--o{ card_faces : has
    cards ||--o{ images : has
    cards ||--o{ art_tags : tagged_with
    cards ||--o{ oracle_tags : tagged_with
    bulk_sync_runs {
        int id
        string bulk_type
        string updated_at
        string local_path
        string status
    }
    cards {
        string scryfall_id
        string oracle_id
        string name
        string type_line
        string oracle_text
        string released_at
    }
    card_faces {
        string card_id
        int face_index
        string name
        string oracle_text
    }
    images {
        string image_id
        string card_id
        string image_version
        string local_path
        string status
    }
    art_tags {
        string card_id
        string tag
        string source
    }
    oracle_tags {
        string card_id
        string tag
        string source
    }
```

Notes:

- `cards`, `card_faces`, and `images` are populated by the current bulk sync pipeline.
- `art_tags` and `oracle_tags` are modeled in SQLite, but real tag-ingestion is still not implemented, so notebook 05 is currently closer to a scaffold than a finished workflow.
- ChromaDB stores semantic text embeddings; SQLite remains the source of truth for card metadata and lexical search.

## Project layout

- `src/mtg_card_intel/` — reusable package modules.
- `notebooks/` — notebook workflow from ingestion to evaluation.
- `tests/` — unit tests using local fixtures and fakes.
- `data/` — runtime data directory for database, caches, and benchmarks.

## Contributor quickstart

Fresh clone setup:

```bash
uv venv
source .venv/bin/activate
uv sync --dev
```

Common first-run paths:

### Local web app

```bash
uv run scraifall setup web
uv run scraifall serve --reload
```

What this does:

- installs the local SQLite card corpus
- prepares the project for the FastAPI web UI
- starts the app on `http://127.0.0.1:8000`

### Local image concept search

```bash
uv run scraifall setup image-search --sets LEA,DOM
uv run jupyter lab notebooks/06_evaluation.ipynb
```

What this does:

- syncs the SQLite card corpus
- caches the scoped `normal` + `art_crop` image corpus for the chosen sets
- builds the local text-to-art image index
- opens the notebook workflow used to evaluate image retrieval quality

### Inspect current local state

```bash
uv run scraifall status
uv run scraifall status --sets LEA,DOM
uv run scraifall status --sets LEA,DOM --json
```

Use `status` to check whether:

- the SQLite database exists
- the text index is fresh
- scoped image files are cached
- the image concept index has been built for the selected sets

Use `--json` when the status output needs to be consumed by notebooks or scripts.

## Web UI

The repository now includes a minimal server-rendered web app built with FastAPI and Jinja templates.
It now includes a landing page, a dedicated `/search` flow for `name`, literal `oracle`, and
semantic `Concept search` queries, a separate `/art-search` flow for image-based retrieval over
the local cached corpus, set filtering for corpus-aligned browsing, a first card detail page,
cached local image rendering when available, shared templates, static assets, and a health route.

Run it locally:

```bash
uv run scraifall serve --reload
```

For a minimal local setup before opening the page:

```bash
uv run scraifall setup web
```

Useful variants:

```bash
# Ensure the semantic text index exists and rebuild it only if stale.
uv run scraifall index text --ensure

# Force a full semantic-index rebuild in ChromaDB.
uv run scraifall index text --rebuild

# Build a scoped multimodal-ready image corpus for selected sets.
uv run scraifall cache-images --corpus --sets LEA,LEB

# Ensure the local image-concept index exists for the scoped corpus.
uv run scraifall index images --sets LEA,LEB --ensure

# Force a full rebuild of the image-concept index.
uv run scraifall index images --sets LEA,LEB --rebuild

# Or cache just one image variant for selected sets.
uv run scraifall cache-images --image-version normal --sets LEA,LEB

# Rebuild SQLite from the already-downloaded bulk file.
uv run scraifall sync --rebuild-db
```

Semantic setup behavior:

- `uv run scraifall setup web` updates SQLite only.
- `uv run scraifall index text --ensure` checks the saved text-index state and only rebuilds ChromaDB when the semantic index is missing or stale.
- `uv run scraifall index text --rebuild` forces a full ChromaDB rebuild even if the index state looks fresh.
- `uv run scraifall cache-images --corpus --sets ...` caches the scoped `normal` + `art_crop` image corpus for later display and visual retrieval.
- `uv run scraifall index images --sets ... --ensure` checks the image-index state and only rebuilds the local text-to-art Chroma index when it is missing or stale.
- `uv run scraifall index images --sets ... --rebuild` forces a full image-index rebuild over the scoped local image corpus.
- Rebuilding SQLite does not imply a forced ChromaDB rebuild; use `index text --rebuild` when a guaranteed semantic refresh is desired.

Recommended setup flow for local image concept search:

```bash
# 1) Sync, cache the scoped corpus, and ensure the image index.
uv run scraifall setup image-search --sets LEA,DOM

# 2) Evaluate image retrieval in the notebook.
uv run jupyter lab notebooks/06_evaluation.ipynb
```

`setup image-search` also saves those sets as the project's default image universe. That default is
used by `/art-search`, image-status reporting, and helper commands until it is overridden.

Manage that saved universe explicitly with:

```bash
uv run scraifall config image-scope --sets LEA,DOM
uv run scraifall config image-scope --clear
```

The setup CLI prints a compact image-corpus and image-index status summary at the end of image-related runs, including the active universe, cached counts, image model, and latest index completion state.

Then open [http://127.0.0.1:8000](http://127.0.0.1:8000).
Useful routes right now:

- `/` — landing page and search playground
- `/search` — dedicated name, Oracle-text, concept-search, and set-filtered results page
- `/art-search` — dedicated art search page over scoped cached `art_crop` images, with one unified query box for text prompts, drag-and-drop uploads, and similar-art jumps from existing cards
- `/cards/{scryfall_id}` — first local card detail page
- `/health` — JSON health payload
- `/static/app.css` — web stylesheet

## Codex MCP server

For the dedicated MCP-server walkthrough, see [`docs/mcp_server.md`](docs/mcp_server.md).
For a ready-to-run course-demo script and prompt set, see
[`docs/mcp_demo_prompts.md`](docs/mcp_demo_prompts.md).

ScrAIFall also exposes a local, read-only MCP server for Codex on the same machine.
This server is intentionally retrieval-only: it can search cards, fetch local cached image paths,
run art search, and run image-to-image similarity search, but it does not sync data, cache
images, or rebuild indexes on demand.

### What it exposes

- `search_cards`
  - wraps `find_cards(...)` for `name`, literal `oracle`, or semantic `concept` search, plus small MTG card filters
  - defaults to the saved image universe when `set_codes` is omitted; pass `all_sets=True` to search the full synced card corpus
- `get_card`
  - returns one card plus cached image availability
- `search_art`
  - wraps text → art retrieval over the local cached image corpus
- `find_similar_art_from_card`
  - finds similar art from one cached card image
- `find_similar_art_from_path`
  - finds similar art from a local reference image path
- `get_card_image`
  - returns absolute local cached image paths for `normal` or `art_crop`
- `get_system_status`
  - returns a compact read-only readiness snapshot for local MCP demos

### Run it locally

```bash
uv run scraifall-mcp
```

For Codex, configure it as a local stdio MCP server. A typical local config looks like:

```toml
[mcp_servers.scraifall]
command = "uv"
args = ["run", "scraifall-mcp"]
cwd = "/absolute/path/to/scraifall"
```

The MCP tools return absolute local image paths from the existing cache. On the same machine,
Codex can then embed those returned paths directly into chat replies as local images.

### Recommended live demo flow

1. Call `get_system_status` and confirm the local corpus and indexes are ready.
2. Run one literal text example through `search_cards`.
3. Run one semantic text example through `search_cards(semantic=...)`, preferably with a high-signal MTG slang query such as `blink creatures` or `good mana dorks`; for the web demo, `loot cards` is also a good stable fallback.
4. Run one semantic image example through `search_art`.
5. Optionally run one image-to-image example through `find_similar_art_from_path`.

For the course-demo flow, show provenance by default in MCP answers:

- exact MCP tool call
- exact backend Python call
- retrieval basis
- original query
- normalized query when semantic lingo normalization applies
- effective set scope / image universe when relevant
- effective MTG filters such as `colors`, `color_identity`, and `mana_value*` when relevant

Search-style MCP responses also include a portable `presentation_guidance` block. This is meant to
carry the most important result-presentation hints directly in the MCP payload so chats outside this
repo do not need local `AGENTS.md` context.

### Readiness and image behavior

- Semantic MCP search stays read-only and blocks when the text index is missing or stale.
- `search_cards` can combine one primary query mode with small structured filters such as printed `colors`, Commander-style `color_identity`, and `mana_value*`.
- `search_cards` defaults to the saved image universe when `set_codes` is omitted; use `all_sets=True` when you explicitly want the full synced MTG corpus.
- Art MCP tools use the saved default image universe when `set_codes` is omitted.
- Art MCP tools never fetch remote images; they search only the locally cached corpus.
- `HEIC` is still out of scope for the demo. Convert uploaded/reference images to `JPEG` or
  `PNG` first.
- For demo answers about `mana dorks`, it is acceptable to keep the raw semantic retrieval call but present only returned cards whose `type_line` includes `Creature`, as long as that presentation-side refinement is stated explicitly.

For MTG-specific filter semantics:

- `colors` means the card's printed colors
- `color_identity` means Commander-style color identity
- `mana_value`, `mana_value_min`, and `mana_value_max` are the public MCP names, even though the Python retrieval layer still maps them to internal `mv` / `cmc` filters

### Suggested project instruction snippet

If Codex is being used heavily against this repo, a useful project instruction is:

```text
Use the ScrAIFall MCP server for MTG card lookup, local image lookup, and art search before falling back to ad hoc repository inspection.
When ScrAIFall returns preferred_image_path values, render them in the reply when the user is asking about art or images.
For image-first requests, prefer a follow-up get_card_image call for the top hits when needed to make image rendering explicit and reliable.
When the user asks for transparency or demo/report detail, include the exact ScrAIFall MCP tool call that was used.
When relevant, also include the backend Python retrieval call and the original versus normalized query.
```

On `/search`, use the `Sets` field to constrain results to one or more set codes such as `LEA,LEB`.
This is especially useful when the local image corpus only covers selected sets and most cards
outside that subset would otherwise show placeholders.

`Concept search` uses the semantic Chroma index. If that index is missing or stale, the web UI
stays read-only and shows the setup helper command instead of building the index automatically.

`Art concept search` is intentionally separate from `/search`. It uses the saved project image
universe when one exists, and otherwise asks for explicit sets. That route stays offline-first and
read-only as well: if the scoped image corpus or image index is missing or stale, the page blocks
retrieval and shows the exact setup command for the current scope, for example
`uv run scraifall setup image-search --sets LEA,DOM`.

The `/art-search` page now uses one primary query surface:

- type a text prompt such as `cat in the art`
- drag and drop an image into the box to switch to uploaded-image similarity search
- click `Choose image` as a file-picker fallback
- arrive from `Find similar art` on a card and reuse that cached card art as the reference image

Uploaded images are temporary request-scoped inputs. They are embedded locally for retrieval, shown
back in the page as a preview, and are not stored in SQLite or added to the persistent image corpus.
For the smoothest local workflow, use `JPEG` or `PNG` files. Some formats such as `.heic` may not
decode in the local Python image stack and will be rejected with a friendly conversion hint instead
of crashing the server.

To display real cached card images in the web UI, build a local image corpus first:

```bash
uv run scraifall cache-images --corpus --sets LEA,LEB
```

The UI is read-only with respect to image acquisition. It prefers cached `normal` images and falls
back to cached `art_crop` images when available.

The `Show match details` control in the advanced section is a browser-side presentation toggle. It
shows or hides explanation text for returned matches without changing the underlying search. Art
results also show a compact similarity score badge by default, and uploaded-image runs explain that
the ranking comes from local image-to-image similarity within the active universe.

You can also build the app object directly from Python:

```python
from mtg_card_intel import create_web_app

app = create_web_app()
```

## Suggested workflow

1. Create a virtual environment.
2. Install the package in editable mode.
3. Run notebooks in order:
   - `01_sync_bulk_data.ipynb`
   - `02_cache_images.ipynb`
   - `03_lexical_baseline.ipynb`
   - `04_semantic_search.ipynb`
   - `05_tags_and_visual_search.ipynb`
   - `06_evaluation.ipynb`

`04_semantic_search.ipynb` now includes an MTG lingo evaluation section that compares raw semantic queries against `normalize_mtg_lingo=True`, with examples split into:

- strong lingo wins such as `blink creatures`
- mixed/incomplete semantic queries such as `cheap wrath in white`
- non-lingo natural-language queries such as `kill any monster`

## Quick start

```bash
cd /Users/daniels/git/scraifall
uv venv
uv sync
```

Then in Python:

```python
from mtg_card_intel import sync_bulk_data, ensure_text_index, find_cards

sync_bulk_data(verbose=True)
ensure_text_index()
results = find_cards(oracle="destroy target creature", top_k=5)
```

## Exported API and examples

The package intentionally exposes a small top-level API for notebooks and scripts.

### `sync_bulk_data`

Reuse the local bulk cache by default, normalize it, and persist it to SQLite. Download a fresh Scryfall bulk only when needed or when you explicitly force it.

```python
from mtg_card_intel import sync_bulk_data

report = sync_bulk_data()
print(report.status, report.row_count, report.local_path)
print(report.downloaded, report.rebuilt_database, report.semantic_index_stale)
```

Common sync variants:

```python
# Reuse the local bulk if it already exists; rebuild SQLite from it when needed.
report = sync_bulk_data()

# Rebuild SQLite from the already-downloaded bulk file.
report = sync_bulk_data(rebuild_db=True)

# Force a fresh download from Scryfall and rebuild SQLite.
report = sync_bulk_data(force_download=True)

# Backward-compatible alias for forcing both steps.
report = sync_bulk_data(force=True)

# Silence notebook logging for a quieter notebook cell.
report = sync_bulk_data(verbose=False)
```

`sync_bulk_data(...)` updates SQLite and also records whether the semantic index should be considered stale. To guarantee a semantic rebuild immediately after sync, call `build_text_index(rebuild=True)` or use `uv run scraifall index text --rebuild`.

### `cache_image_corpus`

Build the primary persistent image dataset for selected sets. This is the recommended image workflow
for the web UI and future multimodal indexing.

```python
from mtg_card_intel import cache_image_corpus

reports = cache_image_corpus(set_codes=["lea", "leb"], verbose=True)
print(reports["normal"].downloaded, reports["art_crop"].downloaded)
```

Common corpus variants:

```python
# Quieter notebook cell.
reports = cache_image_corpus(set_codes=["lea"], verbose=False)

# Re-check every file instead of only downloading missing ones.
reports = cache_image_corpus(set_codes=["lea", "leb"], only_missing=False)
```

### `get_image_cache_summary`

Inspect how much of the local image corpus is currently cached for all cards or for selected sets.

```python
from mtg_card_intel import get_image_cache_summary

summary = get_image_cache_summary(set_codes=["lea"])
print(summary.total_cards, summary.cached_cards_by_version)
```

### `cache_images`

Lower-level helper that caches a single image variant, optionally for a selected set subset.

```python
from mtg_card_intel import cache_images

report = cache_images(
    image_version="art_crop",
    set_codes=["lea"],
    limit=100,
    only_missing=True,
    verbose=True,
)
print(report.downloaded, report.failed)
```

Useful image-cache variants:

```python
# Quieter notebook cell.
report = cache_images(verbose=False)

# Full card renders instead of art crops.
report = cache_images(image_version="normal", set_codes=["lea"], limit=20)

# Re-check every matching image row, not just missing files.
report = cache_images(image_version="art_crop", set_codes=["lea"], only_missing=False)
```

### `build_text_index`

Build the persistent semantic text index in ChromaDB. It runs in batches and prints lightweight progress by default, which is helpful because the first full run can take minutes on CPU. This function is intended for explicit rebuilds.

```python
from mtg_card_intel import build_text_index

index_report = build_text_index(rebuild=True)
print(index_report.collection_name, index_report.indexed_count)
```

Useful indexing variants:

```python
# Quieter notebook cell.
index_report = build_text_index(rebuild=True, verbose=False)

# Smaller batches for more frequent progress updates.
index_report = build_text_index(rebuild=True, batch_size=128)
```

### `ensure_text_index`

Check the saved text-index state and only rebuild the semantic index when it is stale or missing. This is the recommended default for day-to-day notebook use.

```python
from mtg_card_intel import ensure_text_index

index_report = ensure_text_index()
print(index_report.collection_name, index_report.indexed_count, index_report.rebuilt)
```

Useful `ensure_text_index` variants:

```python
# Quieter notebook cell.
index_report = ensure_text_index(verbose=False)

# Rebuild with smaller batches if the state says the index is stale.
index_report = ensure_text_index(batch_size=128)
```

Use `ensure_text_index()` for normal day-to-day work. Use `build_text_index(rebuild=True)` when SQLite has been rebuilt and a forced ChromaDB refresh is required regardless of saved state.

### `build_image_index`

Build the persistent image-concept index in ChromaDB over the cached local `art_crop` corpus. This is the explicit rebuild path for text-to-art search.

```python
from mtg_card_intel import build_image_index

image_index_report = build_image_index(image_version="art_crop", set_codes=["lea"], rebuild=True)
print(image_index_report.collection_name, image_index_report.indexed_count)
```

### `ensure_image_index`

Check the cached local image corpus and only rebuild the image index when the relevant cached images changed.

```python
from mtg_card_intel import ensure_image_index

image_index_report = ensure_image_index(image_version="art_crop", set_codes=["lea"])
print(image_index_report.collection_name, image_index_report.indexed_count, image_index_report.rebuilt)
```

### `find_card_by_name`

Find a card by exact, partial, or fuzzy name.

```python
from mtg_card_intel import find_card_by_name

card = find_card_by_name("Lightning Bolt")
print(card.name, card.oracle_text)

fuzzy = find_card_by_name("Lighning Bolt")
print(fuzzy.name)
```

### `find_cards`

General retrieval entrypoint. It uses a structured keyword-argument style for notebooks and programmatic use. Supported retrieval routes are `name`, literal Oracle text, semantic Oracle text, and structured `filters`.

For semantic queries, the project now also supports an **optional MTG lingo normalization layer**. This is designed for community gameplay vocabulary such as `wrath`, `mana dorks`, `blink`, `aristocrats`, `loot`, and `rummage`. When enabled, it does two things:

- rewrites the semantic query before embedding
- runs a small Oracle-text lexical expansion pass from the detected MTG concepts and boosts cards that match those expansions

This keeps `name` search and literal `oracle` search unchanged, and is exposed in the web UI as the default semantic-search behavior behind the `Interpret MTG slang` control on `/search`.

Structured Oracle-text search:

```python
from mtg_card_intel import find_cards

results = find_cards(oracle="destroy target creature", top_k=5)
for match in results:
    print(match.card.name, match.card.set_code, match.card.released_at)
```

Structured semantic search with filters:

```python
results = find_cards(
    semantic="kill any monster",
    colors=["B"],
    mv=3,
    top_k=5,
)
```

Semantic search with MTG lingo normalization:

```python
from mtg_card_intel import find_cards, normalize_mtg_query

normalized = normalize_mtg_query("good mana dorks")
print(normalized.detected_concepts)
print(normalized.normalized_query)
print(normalized.semantic_query)

results = find_cards(
    semantic="good mana dorks",
    normalize_mtg_lingo=True,
    top_k=5,
)
```

This works best for **actual MTG vocabulary queries** such as `blink creatures` or `good mana dorks`. It is less useful for broad natural-language paraphrases such as `kill any monster`, which are still mostly testing the baseline semantic model rather than the lingo layer itself.

Internally, this is now a small **hybrid heuristic** rather than query rewriting alone: semantic retrieval remains the base signal, and matching Oracle-text lexical expansions such as `destroy all creatures` or `draw a card, then discard` can promote cards that better reflect the MTG concept. For some high-confidence concepts such as `board wipe`, the reranker also applies a stronger concept-specific floor so obvious mass-removal cards do not lose to weak semantic neighbors.

Structured filter-only search:

```python
results = find_cards(
    colors=["B"],
    types=["Creature"],
    rarity="rare",
    has_image=True,
    top_k=10,
)
```

Here, `has_image=True` means the card has at least one cached local image in the ScrAIFall image cache.

Name-only search:

```python
results = find_cards(name="Soul", top_k=10)
```


### `find_cards_by_art_tag`

Experimental/manual helper for cards whose art tags were inserted into SQLite out-of-band.

The repository currently **does not** include a production art-tag ingestion pipeline. In normal day-to-day use, prefer `find_cards_by_image_query(...)` for visual retrieval. `find_cards_by_art_tag(...)` is mainly useful for tests, one-off manual experiments, or future tag-ingestion work.

```python
from mtg_card_intel import find_cards_by_art_tag

results = find_cards_by_art_tag("cat", top_k=10)
for match in results:
    print(match.card.name)
```

### `find_cards_by_image_query`

Run text-to-art concept search over the local cached image corpus. This works only on images that have already been cached locally; it does not fetch remote images on demand.

```python
from mtg_card_intel import find_cards_by_image_query

matches = find_cards_by_image_query(
    "card with a cat in the art",
    set_codes=["lea"],
    colors=["W"],
    mana_value_max=3,
    top_k=10,
    min_score=0.20,
)
print(matches[:3])
```

The image query text describes the art concept, while metadata filters such as `colors`,
`color_identity`, and `mana_value*` constrain which cards may appear in the result set.

Typical workflow for image concept search:

1. Build a scoped local corpus with `cache_image_corpus(...)`
2. Index cached `art_crop` images with `build_image_index(...)` or `ensure_image_index(...)`
3. Query with `find_cards_by_image_query(...)`

### `find_similar_card_art`

Use one already-cached card art image as the reference and retrieve visually similar cards from the local image corpus.

```python
from mtg_card_intel import find_similar_card_art

matches = find_similar_card_art(
    card_id="08fc5e50-c6f7-41ec-815a-5667eefded78",
    set_codes=["lea"],
    colors=["W"],
    top_k=9,
)
print(matches[:3])
```

This is the easiest way to validate image-to-image retrieval because the query image already lives inside the indexed local corpus.

### `find_cards_by_similar_image`

Use an arbitrary local reference image file and retrieve visually similar cards from the cached local corpus.

```python
from mtg_card_intel import find_cards_by_similar_image

matches = find_cards_by_similar_image(
    query_image_path="tmp/reference_art.jpg",
    set_codes=["lea", "dom"],
    color_identity=["R"],
    top_k=9,
    min_score=0.20,
)
print(matches[:3])
```

The query image is embedded locally with the same image model used for the indexed corpus. It is not stored in SQLite.

### `get_settings` and `configure_settings`

Inspect or override where the project stores local data.

```python
from pathlib import Path
from mtg_card_intel import Settings, configure_settings, get_settings

settings = get_settings()
print(settings.database_path)

custom = Settings(
    data_dir=Path("./local-data"),
    raw_dir=Path("./local-data/raw"),
    images_dir=Path("./local-data/images"),
    chroma_dir=Path("./local-data/chroma"),
    database_path=Path("./local-data/mtg_cards.sqlite3"),
    benchmark_path=Path("./local-data/benchmarks/example_queries.json"),
)
configure_settings(custom)
```

### `LocalEmbeddingProvider` and `RemoteEmbeddingProvider`

The retrieval layer defaults to local embeddings, but the provider interface is exposed so the indexing/query stack can evolve later.

```python
from mtg_card_intel import LocalEmbeddingProvider

provider = LocalEmbeddingProvider()
```

`RemoteEmbeddingProvider` currently exists as an extension point and is not implemented.

## Contributing

### 1. Clone and set up the environment

This project uses `uv` for environment and dependency management.

```bash
cd /Users/daniels/git/scraifall
uv venv
uv sync
```

Notes:

- `uv venv` creates the local `.venv/`.
- `uv sync` installs both runtime dependencies and the `dev` dependency group from `pyproject.toml`.
- `uv.lock` should stay committed so contributors get a reproducible environment.

### 2. Verify the environment

```bash
uv run python --version
uv run python -c "import mtg_card_intel; print('ok')"
uv run python -m unittest discover -s tests -v
```

### 3. Format and lint the code

This project uses `black` for formatting and `pylint` for linting. Both tools are configured in `pyproject.toml` so contributors share the same defaults.

Format the Python source and tests:

```bash
uv run black src tests
```

Run the linter on the package code:

```bash
uv run pylint src/mtg_card_intel
```

Notes:

- `black` and `pylint` are installed through the `dev` dependency group.
- The current formatter and linter line length is `100` characters.
- The lint config intentionally allows a few project-shaped patterns such as lazy optional imports and richer config/report dataclasses.

### 4. Work with notebooks

To run a notebook from the command line:

```bash
uv run jupyter execute notebooks/01_sync_bulk_data.ipynb

# Or run with a quieter sync cell after editing the notebook:
# report = sync_bulk_data(verbose=False)
```

The notebooks are intentionally split by stage so contributors can debug and iterate without re-running the whole pipeline every time.

To open the interactive notebook UI locally:

```bash
uv run jupyter lab
```

### 5. Keep the repo clean

Before committing, make sure generated local data is not tracked:

- `.venv/`
- `__pycache__/`
- `.ipynb_checkpoints/`
- `data/raw/`
- `data/images/`
- `data/chroma/`
- local SQLite databases under `data/`

Run this before opening a PR:

```bash
git status
```

If generated files were already added before `.gitignore` was in place, untrack them once:

```bash
git rm -r --cached .venv data/raw data/images data/chroma
git rm --cached data/*.sqlite3 2>/dev/null || true
```

### 6. Suggested contribution flow

1. Sync the environment with `uv sync`.
2. Make a focused change in `src/`.
3. Run `uv run black src tests`.
4. Run `uv run pylint src/mtg_card_intel`.
5. Re-run the most relevant notebook or unit test.
6. Run the full unit test suite.
7. Confirm `git status` only shows intentional source changes.
