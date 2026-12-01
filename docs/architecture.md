# ScrAIFall Architecture Guide

This document explains the whole system from the ground up and describes how the project works end to end.

It is intentionally broader and more detailed than the main `README.md`.

## 1. What this project is

ScrAIFall is a local-first Magic: The Gathering card intelligence system built on top of:

- Scryfall bulk data
- a local SQLite database
- optional local image caching
- optional semantic indexing with ChromaDB
- a Python package named `mtg_card_intel`
- a small FastAPI + Jinja web UI

At a high level, the project does four things:

1. downloads and normalizes card data from Scryfall
2. stores the searchable card corpus locally
3. exposes retrieval APIs for lexical and semantic search
4. provides user-facing interfaces through notebooks and now a web app

---

## 2. Mental model

The project is easiest to understand as four layers:

1. **Ingestion layer**
   - fetches bulk data
   - parses and normalizes cards
   - caches image metadata and optionally images

2. **Storage layer**
   - persists cards, faces, images, sync runs, and tags in SQLite
   - persists semantic vectors in ChromaDB

3. **Retrieval layer**
   - exact / partial name search
   - FTS lexical search
   - semantic search
   - hybrid search

4. **Interface layer**
   - notebooks
   - Python API
   - FastAPI web app

---

## 3. End-to-end system overview

```mermaid
flowchart TD
    A[Scryfall bulk data] --> B[ingest.py]
    B --> C[normalize.py]
    C --> D[(SQLite)]
    C --> E[data/images]
    D --> F[retrieval.py]
    D --> G[embeddings.py]
    G --> H[(ChromaDB)]
    H --> F
    F --> I[Python API]
    F --> J[Notebooks]
    F --> K[FastAPI web app]
```

The important idea is that there is **one backend package** and **multiple interfaces** on top of it.

The notebooks and the web app do not implement their own search systems. They call the same package functions.

---

## 4. Repository structure

```mermaid
flowchart TD
    ROOT[scraifall/] --> SRC[src/mtg_card_intel]
    ROOT --> NOTEBOOKS[notebooks/]
    ROOT --> TESTS[tests/]
    ROOT --> DATA[data/]
    ROOT --> DOCS[docs/]
    ROOT --> README[README.md]
    ROOT --> PYPROJECT[pyproject.toml]

    SRC --> CONFIG[config.py]
    SRC --> INGEST[ingest.py]
    SRC --> NORMALIZE[normalize.py]
    SRC --> STORAGE[storage.py]
    SRC --> EMBEDDINGS[embeddings.py]
    SRC --> RETRIEVAL[retrieval.py]
    SRC --> TYPES[types.py]
    SRC --> INDEX_STATE[index_state.py]
    SRC --> WEB[web/]
```

### Key directories

- `src/mtg_card_intel/`
  - the reusable backend package
- `src/mtg_card_intel/web/`
  - the web app layer
- `notebooks/`
  - exploratory and teaching-oriented workflows
- `tests/`
  - unit and integration-style tests for package and web behavior
- `data/`
  - runtime local data
- `docs/`
  - longer-form project documentation

---

## 5. Configuration and local paths

The configuration object lives in `src/mtg_card_intel/config.py`.

Its main job is to define where data lives locally.

Important paths include:

- `data/raw/`
  - downloaded Scryfall bulk files
- `data/mtg_cards.sqlite3`
  - main SQLite database
- `data/chroma/`
  - persisted vector database files
- `data/images/`
  - cached image files
- `data/benchmarks/example_queries.json`
  - benchmark/evaluation input
- `data/text_index_state.json`
  - semantic index freshness state

### Configuration flow

```mermaid
flowchart LR
    A[get_settings] --> B[Settings object]
    B --> C[data_dir]
    B --> D[database_path]
    B --> E[chroma_dir]
    B --> F[images_dir]
    B --> G[raw_dir]
```

The system is designed to run locally by default, with minimal external infrastructure.

### Current storage footprint

On the current local machine state for this repository, the `data/` directory is approximately:

- `data/` — `1.2G`
- `data/mtg_cards.sqlite3` — `667M`
- `data/chroma/` — `488M`
- `data/raw/default_cards.jsonl.gz` — `76M`
- `data/images/` — `11M`
- `data/benchmarks/` — effectively negligible right now
- `data/text_index_state.json` — effectively negligible right now

These numbers are **snapshots**, not guarantees. They change as the project:

- syncs a newer Scryfall bulk export
- rebuilds or switches semantic indexes
- caches more card images
- adds future tag, benchmark, or derived datasets

### Why the sizes look like this

- The compressed Scryfall bulk file is relatively small because it is a gzipped JSONL archive.
- The SQLite database is much larger because it stores normalized rows, FTS content, and local metadata.
- ChromaDB is also large because embeddings and collection data are persisted on disk.
- The image cache is currently small because only a limited subset of images has been downloaded.

### Rule of thumb

If the project only syncs data and does not build vectors or cache many images, disk usage stays much smaller.
The two biggest storage drivers right now are:

1. `data/mtg_cards.sqlite3`
2. `data/chroma/`

---

## 6. Ingestion pipeline

The ingestion code lives mainly in `src/mtg_card_intel/ingest.py`.

### What ingestion does

- fetch the Scryfall bulk manifest
- pick a bulk dataset such as `default_cards`
- download the `.jsonl.gz` file if necessary
- stream through card records line by line
- normalize each card into local records
- replace the local SQLite tables
- mark the semantic index as stale

### Bulk sync flow

```mermaid
flowchart TD
    A[sync_bulk_data] --> B[Fetch bulk manifest]
    B --> C{Local bulk file exists?}
    C -- yes --> D[Reuse local file]
    C -- no --> E[Download new bulk]
    D --> F[Stream parse jsonl.gz]
    E --> F
    F --> G[normalize_card]
    G --> H[cards rows]
    G --> I[card_faces rows]
    G --> J[images rows]
    H --> K[replace_cards in SQLite]
    I --> K
    J --> K
    K --> L[rebuild FTS]
    L --> M[mark text index stale]
```

### Why it streams instead of loading everything

Scryfall bulk files are large. The code reads them incrementally, which is more memory efficient and more robust.

### Why SQLite is fully replaced on sync

The project currently treats a bulk sync as a full refresh of the local canonical dataset rather than doing complicated row-by-row merges.

That keeps the logic easier to reason about.

---

## 7. Normalization

Normalization lives in `src/mtg_card_intel/normalize.py` and parts of `src/mtg_card_intel/ingest.py`.

Its job is to transform raw Scryfall card objects into the local shape that the rest of the project uses.

### Normalized concepts

- `cards`
  - one main row per stored card object
- `card_faces`
  - one row per face for multi-face cards
- `images`
  - one row per image version per card or face
- `search_text`
  - prebuilt lexical text for FTS and indexing
- `embedding_text`
  - derived composite text used for semantic indexing

### Why normalize early

Because retrieval becomes much simpler if the search system works against a stable local schema instead of raw Scryfall JSON.

---

## 8. SQLite data model

The SQLite storage layer lives in `src/mtg_card_intel/storage.py`.

This is the local source of truth.

### Main tables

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
        string mana_cost
        float cmc
        string type_line
        string oracle_text
        string search_text
        string set_code
        string rarity
        string released_at
        int has_image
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
        string remote_url
        string local_path
        string status
    }
```

### Additional important storage features

- `bulk_sync_runs`
  - keeps audit/history of bulk sync operations
- `cards_fts`
  - FTS5 virtual table for lexical search

### Why SQLite works well here

- no external DB server needed
- great for local notebooks and experimentation
- easy to inspect manually
- good enough for this project scale

---

## 9. Lexical search and FTS

Lexical retrieval is primarily handled in `src/mtg_card_intel/retrieval.py` using SQLite storage helpers from `src/mtg_card_intel/storage.py`.

There are a few different search styles.

### A. Name lookup

Used by:

- `find_card_by_name(...)`
- `find_cards(name=...)`

Behavior:

- exact name lookup first
- partial name search next
- optional fuzzy fallback if explicitly enabled

### B. Oracle lexical search

Used by:

- `find_cards(oracle=...)`

Behavior:

- queries the `cards_fts` table
- matches literal text against name/oracle/type/search_text fields

### FTS flow

```mermaid
flowchart LR
    A[User query] --> B[find_cards oracle=...]
    B --> C[storage.search_fts]
    C --> D[cards_fts MATCH query]
    D --> E[SQLite BM25 ranking]
    E --> F[CardMatch list]
```

### Why FTS matters

Even with embeddings, lexical search remains useful because:

- it is fast
- it is explainable
- it is precise for exact phrases
- it is a strong baseline for debugging

---

## 10. Semantic indexing and vector search

Semantic code lives in `src/mtg_card_intel/embeddings.py` and integrates with `src/mtg_card_intel/retrieval.py`.

### Main ideas

- each card gets an embedding text
- embeddings are stored in persistent ChromaDB
- search compares a query embedding to stored card embeddings

### Semantic flow

```mermaid
flowchart TD
    A[build_text_index] --> B[read cards from SQLite]
    B --> C[build embedding text]
    C --> D[embed in batches]
    D --> E[store in ChromaDB]

    F[semantic query] --> G[embed query]
    G --> H[query Chroma collection]
    H --> I[distances and ids]
    I --> J[map back to CardRecord]
```

### Why there is an index-state file

The project tracks whether the semantic index is fresh relative to the latest bulk sync.

That state lives in `data/text_index_state.json`.

This allows:

- `build_text_index(rebuild=True)` for explicit rebuilds
- `ensure_text_index()` when rebuilding should happen only if needed

### Why semantic search is separate from lexical search

Because these are different retrieval modes:

- lexical search finds exact words and phrases
- semantic search finds conceptual similarity

They answer different types of questions.

---

## 11. Retrieval API

The main public retrieval surface lives in `src/mtg_card_intel/retrieval.py`.

### Main exported functions

- `find_card_by_name(name, fuzzy=True)`
- `find_cards(...)`
- `build_text_index(...)`
- `ensure_text_index(...)`
- `find_cards_by_art_tag(...)`

### `find_cards(...)` is the central API

It supports structured usage like:

- `find_cards(name="Lightning Bolt")`
- `find_cards(oracle="destroy target creature")`
- `find_cards(semantic="kill any monster")`
- `find_cards(semantic="blink creatures", normalize_mtg_lingo=True)`
- `find_cards(colors=["B"], mv=3)`

For semantic queries only, the backend now has an optional **MTG lingo normalization layer**. This layer is data-driven: it detects enabled community gameplay terms such as `wrath`, `mana dorks`, `blink`, `aristocrats`, `loot`, and `rummage`, then rewrites the semantic query into a more MTG-aware phrasing before embedding. In addition, it can run a small Oracle-text lexical expansion pass from the detected concepts and boost cards that match those expansions directly. It does not modify `name` lookup or literal `oracle` lookup, and the web layer exposes it as a semantic-only control with a small query-interpretation panel; in the web UI it is enabled by default.

### Retrieval dispatch flow

```mermaid
flowchart TD
    A[find_cards] --> B{Which selector is set?}
    B -- name --> C[by_name]
    B -- oracle --> D[by_oracle_text]
    B -- semantic --> E[optional lingo normalization]
    E --> F[semantic embedding query]
    E --> G[Oracle-text lexical expansion pass]
    F --> H[merge and rerank]
    G --> H
    B -- filters only --> I[by_filters]
```

### MTG lingo normalization

The lingo layer is intentionally modest in this first milestone:

- in the Python API it is opt-in via `normalize_mtg_lingo=True`; in the web semantic-search UI it is enabled by default and can be turned off explicitly
- it only affects `semantic=` queries
- it preserves the original query and produces a normalized semantic query for debugging
- it keeps a curated list of lexical expansions per concept
- it uses those expansions in a small Oracle-text lexical pass to boost semantically relevant cards
- for some high-confidence concepts such as `mass_removal`, it can apply a stronger concept-specific rerank floor so obvious wipe cards are promoted above weak semantic-only neighbors

This keeps the feature easy to test in notebooks without changing existing name/oracle behavior, while making high-value MTG slang such as `board wipe` or `blink` less dependent on the embedding model alone.

### What happens to a semantic query with lingo enabled

The important detail is that the system does **not** replace semantic retrieval with rules. It runs a
small domain-specific assist layer before and after the normal semantic search.

```mermaid
flowchart TD
    A[User semantic query\n"board wipe"] --> B[normalize_mtg_query]
    B --> C{Known enabled\nMTG lingo?}
    C -- no --> D[Use original query as semantic query]
    C -- yes --> E[Detect concept\nmass_removal]
    E --> F[Build normalized semantic query\n"board wipe; concepts: remove many permanents or clear the battlefield, especially creatures"]
    E --> G[Collect lexical expansions\n"destroy all creatures"\n"all creatures"\n"each creature"]
    D --> H[Embed semantic query]
    F --> H
    H --> I[Vector search in text index]
    G --> J[Scoped Oracle-text FTS lookups]
    I --> K[Merge candidates by oracle_id]
    J --> K
    K --> L[Heuristic rerank\nsemantic score + lexical boosts + concept strength]
    L --> M[Return top-k grouped cards\nwith explanation and provenance]
```

In pseudocode, the path is roughly:

```text
if query mode is not semantic:
    do the normal name/oracle/filter path

normalized = normalize_mtg_query(query) if normalize_mtg_lingo else passthrough
semantic_query = normalized.semantic_query

semantic_candidates = vector_search(semantic_query)

if normalized detected concepts with lexical expansions:
    lexical_candidates = oracle_text_search(each expansion)
    merged = merge_by_oracle_id(semantic_candidates, lexical_candidates)
    reranked = boost_cards_with_lexical_hits(merged, concept_strength)
else:
    reranked = semantic_candidates

return top_k(reranked)
```

This is why `normalize_mtg_lingo=True` helps most on queries such as `board wipe`, `mana dork`, or
`blink creatures`. The semantic index still does the main retrieval work, but the lingo layer gives
it a more MTG-shaped query and a small lexical correction path when the community term maps cleanly
to Oracle wording.

### Deduplication

Results are grouped by `oracle_id` when possible and prefer the earliest printing.

This is why the system usually returns one representative printing rather than many reprints of the same card text.

---

## 12. Images

The current project has three image-related pieces:

1. **image metadata in SQLite**
2. **optional local binary image cache**
3. **optional image embeddings in ChromaDB**

### Current state

- image rows are generated during ingestion
- `cache_image_corpus(...)` is the main workflow for building a persistent local image corpus
- `cache_images(...)` remains available as a lower-level single-version helper
- `build_image_index(...)` and `ensure_image_index(...)` index cached `art_crop` images into the `art_images` Chroma collection
- `find_cards_by_image_query(...)` runs text-to-art concept search over that local image index
- `uv run scraifall setup image-search --sets ...` is the recommended reproducible setup step outside notebooks
- `setup image-search` also persists the selected sets as the project's default image universe for `/art-search`
- `uv run scraifall config image-scope --sets ...` and `--clear` manage that saved default explicitly
- the web app renders cached local images when present and falls back to placeholders otherwise
- by default, only the `normal` and `art_crop` image variants are persisted in SQLite metadata

### Recommended setup flow

For contributors or fresh environments, the most reproducible local image-search flow is:

1. `uv run scraifall setup image-search --sets LEA,DOM`
2. open `notebooks/06_evaluation.ipynb`

The setup CLI now prints image-corpus coverage and image-index state after image-related operations.
That summary is meant to answer a few operational questions immediately:

- which set scope was prepared
- how many `normal` and `art_crop` images are cached locally
- which image embedding model was used
- whether the image index is missing, fresh, or rebuilt

When a project-level default image universe is present, the web app uses it as the fallback scope
for `/art-search`, image-corpus status panels, and setup/cache helper commands without forcing the
main input field to enumerate every saved set code.

### Scoped image corpus

The image workflow is intentionally narrower than the text corpus.

- text search still runs across all synced cards
- image caching is scoped to explicit `set_code` subsets
- the resulting image files are meant to be kept for both UI rendering and future multimodal work

This keeps the image dataset manageable while preserving a clean path toward image embeddings.

### Three-layer image design

- SQLite stores image metadata, cache status, and run records
- `data/images/` stores the actual cached binary files
- ChromaDB stores image embeddings for both text-to-art and image-to-image retrieval

Raw image binaries are intentionally kept out of SQLite.

For image-to-image retrieval, the query image is embedded locally at request time with the same
image model used for the indexed corpus. That temporary query embedding is not stored in SQLite.

### Why only `normal` and `art_crop`

Scryfall exposes several image variants, but storing metadata for every single one creates a lot of
rows and index overhead in SQLite. This project now keeps only:

- `normal`
- `art_crop`

That is a practical default because:

- `normal` is useful for card inspection and future detail-page rendering
- `art_crop` is useful for art-focused and future visual-search workflows
- the database stays smaller than if it stored every Scryfall image variant

### Current display behavior

- the web UI prefers cached `normal` images
- it falls back to cached `art_crop` images
- if neither exists locally, the UI shows a placeholder and explains that the card is outside the local image corpus

---

## 13. Tags and image concept search

The schema includes `art_tags` and `oracle_tags`, but real production tag ingestion is not fully implemented yet.

That means:

- the tables exist
- the retrieval API exists for art tags
- the real pipeline for populating those tags is still incomplete

Notebook 05 now focuses on the local image corpus plus image embeddings for text-to-art retrieval. Tag-based retrieval remains manual/experimental until a real ingestion pipeline exists.

### Planned visual-search progression

1. art-tag based retrieval
2. text-to-art image embedding retrieval over cached `art_crop`
3. image-to-image retrieval over the same cached `art_crop` corpus
4. future multimodal retrieval

### Current image retrieval entrypoints

- `find_cards_by_image_query(...)`
  - text-to-art concept retrieval over the local cached image corpus
- `find_similar_card_art(...)`
  - uses one already-cached card art image as the reference
- `find_cards_by_similar_image(...)`
  - uses an arbitrary local image file as the reference query

All three entrypoints reuse the same scoped `art_images` Chroma collection and dedupe results by
`oracle_id` before returning card matches.

---

## 14. Web app architecture

The web app lives in `src/mtg_card_intel/web/`.

### Web stack

- **FastAPI**
  - HTTP routing and request handling
- **Jinja**
  - server-side HTML templates
- **plain CSS**
  - no JS framework or frontend build step yet

### Why this stack was chosen

Because it is simple, local-friendly, and lets the backend stay in Python.

### Current routes

- `/`
  - landing page and search playground
- `/search`
  - dedicated search results page with `name`, `oracle`, `semantic`, and `set_codes` controls
- `/art-search`
  - dedicated image-first results page with one unified query surface, saved-universe fallback, and scoped art retrieval
- `/cards/{scryfall_id}`
  - card detail page
- `/health`
  - JSON health route

### Web request flow

```mermaid
flowchart TD
    A[Browser request] --> B[FastAPI route]
    B --> C[Parse query params into SearchControls]
    C --> D{Query mode}
    D -- name --> E[find_cards name=...]
    D -- oracle --> F[find_cards oracle=...]
    D -- semantic --> G[Check text-index state]
    G -- fresh --> H[find_cards semantic=...]
    G -- stale/missing --> I[Render helper message]
    E --> J[Build template context]
    F --> J
    H --> J
    I --> J
    J --> K[Jinja template renders HTML]
    K --> L[Browser receives page]
```

### Art-search request flow

```mermaid
flowchart TD
    A[Browser request to /art-search] --> B[FastAPI route]
    B --> C[Parse ArtSearchControls or uploaded image]
    C --> D{Explicit sets or saved universe?}
    D -- no --> E[Render validation/help message]
    D -- yes --> F[Check active image universe and image-index state]
    F -- stale or missing --> G[Render setup helper command]
    F -- fresh --> H{Active input type}
    H -- text prompt --> I[find_cards_by_image_query]
    H -- reference card --> J[find_similar_card_art]
    H -- uploaded image --> K[find_cards_by_similar_image]
    I --> L[Prefer cached normal then art_crop URLs]
    J --> L
    K --> L
    L --> M[Jinja renders image-first results and reference context]
    E --> M
    G --> M
```

The current web app exposes both text-to-art and image-to-image retrieval through `/art-search`.
The page uses one primary search surface: text by default, uploaded-image similarity when a file is
dropped or chosen, and cached reference-card similarity when the user follows `Find similar art`
from a result or card detail page.

For reporting purposes, it is useful to think of `/art-search` as a controlled demo surface over a
local image universe rather than an open-ended web search box. Retrieval quality depends directly
on which sets are present in that universe and which cached `art_crop` images were indexed.

Uploaded images remain temporary request-scoped inputs. They are embedded locally for retrieval and
shown back as previews in the rendered page, but they are not stored in SQLite or added to the
persistent local image corpus.
If the local image stack cannot decode an uploaded format, the route returns a user-facing
validation message asking for a `JPEG` or `PNG` instead of surfacing a server error.

## 15. Local MCP interface for Codex

For the implementation-focused walkthrough of the MCP layer itself, see
[`docs/mcp_server.md`](mcp_server.md).

In addition to notebooks, CLI commands, and the FastAPI web UI, the project now exposes a local
read-only MCP server for Codex running on the same machine.

### Why add MCP here

- it gives Codex a first-class tool surface instead of forcing repository inspection for every MTG lookup
- it reuses the same retrieval layer as notebooks and the web app
- it can return absolute local cached image paths, which are useful for local in-chat rendering
- it keeps the demo offline-first because image answers come from the existing local cache only

### Current transport and scope

- transport: local `stdio`
- entrypoint: `uv run scraifall-mcp`
- behavior: read-only
- out of scope for v1: sync, cache, rebuild, remote HTTP transport, and ChatGPT packaging

### MCP tool surface

- `search_cards`
  - wraps `find_cards(...)`
- `get_card`
  - fetches one card and reports cached image availability
- `search_art`
  - wraps text → image retrieval with `find_cards_by_image_query(...)`
- `find_similar_art_from_card`
  - wraps `find_similar_card_art(...)`
- `find_similar_art_from_path`
  - wraps `find_cards_by_similar_image(...)`
- `get_card_image`
  - returns cached local image paths for `normal` and `art_crop`
- `get_system_status`
  - returns a compact read-only readiness snapshot for Codex demos

### Image delivery design

The MCP server does not return raw image bytes.

Instead it returns:

- structured card metadata
- cached image availability by variant
- one preferred absolute local image path

That keeps the server lightweight and matches the current local Codex workflow: a tool returns an
absolute on-disk path, and the assistant can embed that path into a reply on the same machine.

### Readiness behavior

- semantic MCP search blocks if the text index is missing or stale
- art MCP search blocks if the saved or explicit image universe has no cached `art_crop` corpus
- art MCP search also blocks if the scoped image index is missing or stale
- unsupported local reference formats such as `.heic` return a friendly conversion message rather
  than attempting to decode or fetch remotely

For the demo-oriented MCP flow, the intended order is:

1. `get_system_status`
2. literal text example
3. semantic text example
4. semantic image example
5. optional image-to-image example

### Important files

- `src/mtg_card_intel/web/app.py`
  - routes and controller logic
- `src/mtg_card_intel/web/templates/base.html`
  - shared page layout
- `src/mtg_card_intel/web/templates/_search_form.html`
  - shared search form partial
- `src/mtg_card_intel/web/templates/_search_results.html`
  - shared result list partial
- `src/mtg_card_intel/web/templates/search.html`
  - dedicated search page
- `src/mtg_card_intel/web/templates/art_search.html`
  - dedicated art concept search page
- `src/mtg_card_intel/web/templates/_art_search_form.html`
  - unified text-or-image art-search surface with project-default or explicit set scope
- `src/mtg_card_intel/web/templates/_art_search_results.html`
  - image-first art-search results partial with score badges and optional match details
- `src/mtg_card_intel/web/templates/_art_search_form_scripts.html`
  - drag/drop, upload preview, and unified art-search box behavior
- `src/mtg_card_intel/web/templates/card_detail.html`
  - first detail page

---

## 16. How the landing page differs from the search page

This is an intentional split.

### `/`

Purpose:

- project entry point
- control playground
- status/info page

### `/search`

Purpose:

- actual results page
- bookmarkable search URL
- reusable route for richer query behavior, including corpus-aligned set filtering

This split makes the web app easier to evolve.

---

## 17. Card detail page flow

The detail route works like this:

```mermaid
flowchart LR
    A[/cards/{id}] --> B[FastAPI route]
    B --> C[SQLiteStore.fetch_card_by_id]
    C --> D{Found?}
    D -- yes --> E[Render card_detail.html]
    D -- no --> F[Render card_not_found.html with 404]
```

This is deliberately simple and useful as a first vertical slice.

---

## 18. Testing strategy

The test suite lives in `tests/`.

### Main test groups

- `tests/test_ingest.py`
  - sync behavior
  - image cache behavior
  - progress logging behavior
- `tests/test_retrieval.py`
  - name search
  - lexical search
  - semantic search
  - hybrid search
  - deduplication
  - text-to-art image retrieval
  - image-to-image retrieval
- `tests/test_web.py`
  - landing page
  - search page
  - fuzzy search flow
  - filters
  - card detail page
  - missing card 404

### Testing philosophy

The tests seed temporary local data and verify behavior without needing a real production database.

This keeps test runs fast and deterministic.

---

## 19. What happens when you run typical commands

### `sync_bulk_data(verbose=True)`

```mermaid
flowchart TD
    A[sync_bulk_data] --> B[bulk manifest]
    B --> C[local bulk reuse or download]
    C --> D[normalize cards]
    D --> E[replace SQLite data]
    E --> F[mark semantic index stale]
```

### `ensure_text_index()`

```mermaid
flowchart TD
    A[ensure_text_index] --> B[read text_index_state.json]
    B --> C{fresh?}
    C -- yes --> D[skip rebuild]
    C -- no --> E[build_text_index]
```

### `find_cards(name="Lightning Bolt")`

```mermaid
flowchart TD
    A[find_cards name=...] --> B[by_name]
    B --> C[exact match]
    C --> D[partial match candidates]
    D --> E[dedupe by oracle_id]
    E --> F[return CardMatch list]
```

---

## 20. Current limitations

These are important for understanding the current state honestly.

### Implemented well enough now

- bulk sync
- local SQLite source of truth
- FTS lexical search
- semantic text indexing
- notebook workflows
- web landing page
- dedicated search page
- card detail page

### Still partial or future-facing

- full art-tag ingestion pipeline
- richer Scryfall-like query parser
- rulings/combo assistant/chatbot workflow
- richer image-corpus controls in the UI

The current web UI already exposes `Name`, `Oracle`, and `Concept` search modes for text search,
plus a dedicated `/art-search` page for scoped art concept retrieval.

---

## 21. Recommended way to read the code

For a deep code-reading pass, this order works well:

1. `src/mtg_card_intel/config.py`
2. `src/mtg_card_intel/types.py`
3. `src/mtg_card_intel/normalize.py`
4. `src/mtg_card_intel/storage.py`
5. `src/mtg_card_intel/ingest.py`
6. `src/mtg_card_intel/retrieval.py`
7. `src/mtg_card_intel/embeddings.py`
8. `src/mtg_card_intel/web/app.py`
9. `src/mtg_card_intel/web/templates/`
10. `tests/`

That order goes from foundational concepts to user-facing behavior.

---

## 22. Suggested next milestones

### Near-term web milestones

1. add structured filters such as color and mana value
2. make image corpus status react to the active `set_codes` filter
3. optionally add HTMX for smoother interactions
4. add semantic-result tuning controls such as score thresholds

### Longer-term product milestones

1. rulings-oriented assistant
2. combo discovery workflows
3. image understanding
4. richer evaluation benchmarks

---

## 23. Summary in one paragraph

ScrAIFall is a local-first MTG intelligence stack where Scryfall bulk data is normalized into SQLite, optionally indexed semantically in ChromaDB, queried through a reusable Python retrieval layer, and surfaced through notebooks and a growing FastAPI web UI. The most important design choice is that there is one shared backend package and multiple interfaces on top of it, which keeps the system understandable and avoids duplicate logic.
