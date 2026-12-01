# ScrAIFall MCP Server

This document explains how the local ScrAIFall MCP server works, what it exposes, and how it fits into the rest of the project.

For the course-demo prompt pack built around this server, see [`mcp_demo_prompts.md`](mcp_demo_prompts.md).

## Purpose

The MCP server gives Codex a small, explicit, read-only tool surface for this repository.

Instead of making Codex inspect the repository or guess how to query the local data stack, the
server exposes the existing retrieval layer directly:

- card search
- card lookup
- art concept search
- similar-art search from a card
- similar-art search from a local image path
- cached image lookup

The v1 goal is local developer ergonomics, not a hosted service.

## System context

At a high level, the MCP server sits beside the existing local interfaces and reuses the same
backend package.

```text
                           +----------------------+
                           |   Scryfall bulk data |
                           +----------+-----------+
                                      |
                                      v
                           +----------------------+
                           |   Local SQLite data   |
                           |   + cached images     |
                           |   + Chroma indexes    |
                           +----------+-----------+
                                      |
                 +--------------------+--------------------+
                 |                    |                    |
                 v                    v                    v
      +------------------+  +------------------+  +------------------+
      | Notebooks / API  |  |   FastAPI web    |  |    MCP server    |
      |  Python usage    |  |      UI          |  |  for Codex/LLMs  |
      +------------------+  +------------------+  +------------------+
```

This is an important architectural point for the course project: the MCP server is **not** a new
search engine. It is another interface over the same local system.

## Why MCP here

ScrAIFall already has three local interfaces:

- Python/notebooks
- CLI commands
- FastAPI web UI

The MCP server adds a fourth interface aimed specifically at Codex and similar MCP-capable clients.

That matters because:

- the retrieval logic already exists and should be reused
- Codex can call tools more reliably than it can infer project internals ad hoc
- local cached images can be returned as absolute file paths for direct rendering in chat
- the server can stay offline-first and read-only

## Transport and runtime model

The current implementation is a **local stdio MCP server**.

That means:

- Codex launches the server as a child process
- requests and responses travel over standard input/output
- the server runs on the same machine as the repository and local data
- there is no remote HTTP deployment in v1

The entrypoint is:

```bash
uv run scraifall-mcp
```

The console script is defined in `pyproject.toml` and points at:

- `mtg_card_intel.mcp_server:main`

### Process view

```text
 +-------------------+          stdio           +------------------------+
 | Codex / MCP client| <----------------------> | uv run scraifall-mcp   |
 +---------+---------+                          +-----------+------------+
           |                                                |
           | tool calls                                      |
           v                                                v
   +------------------+                           +----------------------+
   | MCP tool request |                           | mtg_card_intel       |
   | JSON-like input  |                           | .mcp_server          |
   +------------------+                           +----------+-----------+
                                                             |
                                                             v
                                            +-------------------------------+
                                            | retrieval.py / storage.py /   |
                                            | config.py / index_state.py    |
                                            +-------------------------------+
```

## Design constraints

The MCP server is intentionally conservative.

### Read-only

It does **not**:

- sync Scryfall bulk data
- cache images
- rebuild text indexes
- rebuild image indexes
- mutate SQLite, Chroma, or the image cache

It only reads the current local project state.

### Local-image only

For images, the MCP server uses the existing local cache only.

It does **not** fetch remote Scryfall images on demand.

## File location

The implementation lives in:

- `src/mtg_card_intel/mcp_server.py`

That module contains two layers:

1. **repo-facing handler functions**
   - plain Python functions that wrap the project retrieval layer
2. **MCP registration layer**
   - the part that registers those handlers as MCP tools and runs the stdio server

This split keeps most behavior testable without requiring a live MCP client.

### Internal module structure

```text
src/mtg_card_intel/mcp_server.py
|
+-- handler helpers
|   +-- input normalization
|   +-- readiness checks
|   +-- result serialization
|   +-- image-path resolution
|
+-- repo-facing tool wrappers
|   +-- search_cards_tool(...)
|   +-- get_card_tool(...)
|   +-- search_art_tool(...)
|   +-- find_similar_art_from_card_tool(...)
|   +-- find_similar_art_from_path_tool(...)
|   +-- get_card_image_tool(...)
|
+-- MCP registration
|   +-- create_mcp_server()
|   +-- MCPServer tool definitions
|
+-- entrypoint
    +-- main()
```

## Tool surface

The current v1 tools are:

### `search_cards`

Wraps `find_cards(...)`.

Inputs:

- `name`
- `oracle`
- `semantic`
- `colors`
- `color_identity`
- `mana_value`
- `mana_value_min`
- `mana_value_max`
- `set_codes`
- `all_sets`
- `top_k`
- `semantic_min_score`
- `normalize_mtg_lingo`
- `has_image_only`

Behavior:

- enforces the same “one primary query mode” rule as the web app
- supports name, literal Oracle, or semantic search
- supports a small structured filter layer for printed colors, color identity, and mana value
- defaults to the saved image universe when `set_codes` is omitted
- supports `all_sets=True` as an explicit escape hatch for the full synced card corpus
- preserves set filtering and cached-local-image filtering
- blocks semantic search when the text index is missing or stale
- when `normalize_mtg_lingo=True`, semantic search can also boost Oracle-text lexical matches from curated MTG lingo expansions
- every search-style MCP response now includes a portable `presentation_guidance` block so chats outside this repo do not need local `AGENTS.md` context to know how ScrAIFall results should usually be presented

Presentation guidance for demos:

- for `mana dork` / `mana creatures` queries, the current backend may still retrieve some noncreature mana sources because the lingo layer does not yet enforce a hard creature-type constraint
- for course-demo answers, it is acceptable to keep the raw `search_cards(...)` retrieval call but present only results whose returned `type_line` contains `Creature`
- when doing that, say so explicitly in the answer so the distinction between backend retrieval and demo presentation remains transparent

Filter semantics:

- `colors` means the card's printed colors
- `color_identity` means Commander-style color identity
- `mana_value*` is the public MCP vocabulary and maps to the existing internal mana-value filters
- `has_image_only=True` means the card must have at least one cached local image in the ScrAIFall image cache
- valid color values are `W`, `U`, `B`, `R`, and `G`
- `mana_value` is exact-match, while `mana_value_min` and `mana_value_max` define a range

### `get_card`

Fetches one card by `scryfall_id`.

Returns:

- card metadata
- cached image availability
- preferred local image path when one exists

### `search_art`

Wraps `find_cards_by_image_query(...)`.

Inputs:

- `query`
- `set_codes`
- `colors`
- `color_identity`
- `mana_value`
- `mana_value_min`
- `mana_value_max`
- `top_k`
- `image_min_score`

Behavior:

- runs text → art retrieval over the cached `art_crop` corpus
- uses the saved default image universe when `set_codes` is omitted
- accepts metadata filters for printed colors, color identity, and mana value
- blocks when the scoped image corpus or image index is not ready

### `find_similar_art_from_card`

Wraps `find_similar_card_art(...)`.

Inputs:

- `card_id`
- `set_codes`
- `colors`
- `color_identity`
- `mana_value`
- `mana_value_min`
- `mana_value_max`
- `top_k`
- `image_min_score`

Behavior:

- uses a cached card image as the reference image
- searches for visually similar art in the active image universe
- accepts metadata filters for printed colors, color identity, and mana value

### `find_similar_art_from_path`

Wraps `find_cards_by_similar_image(...)`.

Inputs:

- `local_image_path`
- `set_codes`
- `colors`
- `color_identity`
- `mana_value`
- `mana_value_min`
- `mana_value_max`
- `top_k`
- `image_min_score`

Behavior:

- embeds a local reference image
- searches against the cached `art_crop` image index
- accepts metadata filters for printed colors, color identity, and mana value
- returns a friendly error for unsupported formats or unreadable files

### `get_card_image`

Inputs:

- `card_id`
- `variant` (`normal` or `art_crop`, optional)

Returns:

- available cached paths by variant
- one preferred absolute local path
- alt text / message payload

This is the main image-delivery helper for “show me this card in chat”.

### `get_system_status`

Returns a compact read-only readiness snapshot for local Codex demos.

It reports:

- SQLite presence and path
- text-index readiness
- saved/default image-universe scope
- image-corpus coverage for the active universe
- image-index readiness
- text/image embedding runtime loaded state when cheaply available
- a small `demo_readiness` section for literal text, semantic text, art concept, and image-to-image demos

### Recommended image-first calling pattern

For image-heavy requests, a good Codex pattern is:

1. call `search_art`, `search_cards`, or a similar-art tool to rank results
2. take the top few cards the assistant wants to present
3. call `get_card_image` for those cards to make image rendering explicit

This follow-up is not always strictly necessary because search results already include
`preferred_image_path`, but it makes the assistant's behavior more reliable in practice for
prompts such as:

- "show me cards with fire in the art"
- "find similar art and display the top 3 images"
- "show me the cached images for the best results"

Conceptually:

```text
search_art(...) or search_cards(...)
        |
        v
ranked card results
        |
        v
get_card_image(card_id=top_hit_1)
get_card_image(card_id=top_hit_2)
get_card_image(card_id=top_hit_3)
        |
        v
Codex renders the returned local image paths in the reply
```

## Demo transparency and exact query reporting

For a software-course demo, it is often useful to show not just the result, but also the exact
tool invocation and backend retrieval call that produced it. In the demo-ready ScrAIFall flow,
that provenance should be shown by default rather than only on request.

The recommended transparency ladder is:

1. show the user-facing result
2. show the exact MCP tool call
3. show the corresponding backend Python retrieval call
4. show the retrieval basis
5. when semantic normalization was involved, show the original query and normalized query
6. when image scope matters, show the active image universe / set scope

### Recommended provenance block

For demo-oriented answers, a compact block like this is the default presentation:

```text
How this result was produced
- MCP tool: search_art(query="cats in the art", set_codes=["lea","dom"], top_k=6, image_min_score=0.2)
- Backend call: find_cards_by_image_query(query="cats in the art", set_codes=["lea", "dom"], top_k=6, min_score=0.2)
- Retrieval basis: local cached image corpus + local image index
- Image universe: LEA,DOM
```

When semantic normalization is relevant, extend it with:

```text
- Original query: "good mana dorks"
- Normalized semantic query: "mana creatures that accelerate mana"
```

This makes the project easier to explain academically because it separates:

- what Codex called
- what ScrAIFall executed
- what local data/indexes the result depended on

## Recommended live demo flow

For a stable Codex-first demo, use the MCP server in this order:

1. call `get_system_status`
2. run one literal text example with `search_cards`
3. run one semantic text example with `search_cards(semantic=...)`
4. run one semantic image example with `search_art`
5. optionally run one image-to-image example with `find_similar_art_from_path`

This keeps the live demo predictable and makes the current local state visible before retrieval.

## Request flow examples

The MCP handlers follow a consistent pattern: validate input, check readiness, call the shared
retrieval layer, then serialize the result into a stable tool response.

### Example A — card semantic search

```text
User asks Codex:
    "find blink creatures in white and blue"

        |
        v
search_cards(semantic="blink creatures", colors=["W", "U"])
        |
        +--> validate one active query mode
        |
        +--> check text-index readiness
        |      |
        |      +--> if stale/missing: return blocked + helper command
        |
        +--> call find_cards(...)
        |
        +--> serialize CardMatch results
        |
        v
return {results, query_info, universe_info, status, message}
```

### Example B — art concept search

```text
User asks Codex:
    "show cards with stormy sea art"

        |
        v
search_art(query="stormy sea", set_codes=None)
        |
        +--> resolve image universe
        |      |
        |      +--> explicit set_codes, else saved default universe
        |
        +--> check image-corpus + image-index readiness
        |      |
        |      +--> if missing/stale: return blocked + setup command
        |
        +--> call find_cards_by_image_query(...)
        |
        +--> attach cached image paths
        |
        v
return art-focused results with preferred local image paths
```

### Example C — image-to-image similarity search

```text
Local reference image path
        |
        v
find_similar_art_from_path(local_image_path="...")
        |
        +--> validate file path / decodable image format
        +--> resolve image universe
        +--> check image-index readiness
        +--> call find_cards_by_similar_image(...)
        +--> attach cached art/image paths
        |
        v
return ranked visually similar cards
```

## Response shape

The server uses a stable, explicit response contract.

### Search tools

The search-style tools return:

- `results`
- `query_info`
- `universe_info`
- `status`
- `message`

#### `results`

Each card result includes:

- `scryfall_id`
- `oracle_id`
- `name`
- `set_code`
- `released_at`
- `type_line`
- `oracle_text`
- `mana_cost`
- `rarity`
- `collector_number`
- `score`
- `mode`
- `explanation`
- `image_paths`
- `preferred_image_path`

### Status values

The current status model is:

- `ready`
  - retrieval ran successfully
- `empty`
  - retrieval ran, but returned no results
- `blocked`
  - retrieval did not run because local state was not ready or the request was invalid

This makes the server easier for Codex to use, because it can distinguish:

- “no matches”
- from “the system is not prepared yet”

## Image path behavior

The server returns **absolute local image paths**, not image bytes.

That is a deliberate design choice.

### Why absolute paths

Because Codex on the same machine can often render a local file path directly in its reply.

That keeps the MCP server simple:

- no binary payload transport
- no temporary hosting layer
- no separate image proxy
- no remote fetch requirement

### Variant preference

The server generally prefers:

- `normal` for card-display answers
- `art_crop` for art-focused answers

But it returns both when available.

In the current MCP presentation contract, this is mode-specific by default: `search_cards` answers
should prefer `normal`, while `search_art` and similar-art answers should prefer `art_crop`.

### Image-delivery path

```text
MCP result
   |
   +-- image_paths.normal   -> /absolute/path/to/..._normal.jpg
   +-- image_paths.art_crop -> /absolute/path/to/..._art_crop.jpg
   +-- preferred_image_path -> one of the above
   |
   v
Codex reply can embed the returned local path directly
```

For image-oriented prompts, the assistant should prefer actually rendering those local paths in the
reply instead of only summarizing card names and scores.

## Readiness checks

The MCP layer reuses the project’s existing notions of readiness instead of inventing new ones.

### Semantic text search readiness

Semantic search is blocked when:

- the SQLite corpus is missing
- the text index state file is missing
- the text index is stale
- the text index was built against an older sync run

The server returns a helper message that points the user to commands such as:

- `uv run scraifall setup web --semantic`
- `uv run scraifall index text --ensure`
- `uv run scraifall index text --rebuild`

### Image search readiness

Art tools are blocked when:

- there is no saved default image universe and no explicit `set_codes`
- the active image universe has no cached `art_crop` images
- the scoped image index is missing or stale

The helper message points to:

- `uv run scraifall setup image-search --sets ...`

### Readiness decision view

```text
                +---------------------------+
                | incoming MCP search call  |
                +-------------+-------------+
                              |
                              v
                  +-----------------------+
                  | is local SQLite ready? |
                  +-----+-----------------+
                        |
             no         | yes
        +---------------+---------------+
        |                               v
        |                  +---------------------------+
        |                  | does this tool need text  |
        |                  | index or image index?     |
        |                  +------+--------------------+
        |                         |
        |                         v
        |             +-------------------------------+
        |             | is required index fresh and   |
        |             | scoped data available?        |
        |             +------+------------------------+
        |                    |
        |         no         | yes
        |   +----------------+----------------+
        |   |                                 |
        v   v                                 v
 blocked response                   call retrieval backend
 + helper message                            |
                                             v
                                  ready or empty response
```

## Image universe behavior

The art tools use this precedence order:

1. explicit `set_codes` passed to the tool
2. saved default image universe from project settings
3. otherwise block with a setup/help message

This matches the current web art-search behavior.

## How it fits the rest of the architecture

The MCP server does not implement independent retrieval logic.

It sits on top of the same backend layers as the other interfaces:

- `config.py`
- `storage.py`
- `retrieval.py`
- `index_state.py`
- `lingo.py`

Conceptually:

```text
Codex / MCP client
    -> MCP tool call
    -> mtg_card_intel.mcp_server
    -> retrieval/storage helpers
    -> SQLite + Chroma + cached images
```

Another useful way to frame this for a software-course audience is as an interface layering model:

```text
+-------------------------------------------------------------+
| Interface layer                                             |
|  notebooks | CLI | web UI | MCP server                      |
+-----------------------------+-------------------------------+
| Application/service layer    | retrieval.py / mcp_server.py |
+-----------------------------+-------------------------------+
| data-access layer            | storage.py / config.py       |
+-----------------------------+-------------------------------+
| persistence layer            | SQLite | Chroma | image files|
+-------------------------------------------------------------+
```

This keeps the system coherent:

- notebooks, web UI, and MCP all share the same backend logic
- changes to retrieval behavior can stay centralized
- tests can target the shared behavior rather than multiple reimplementations

## Typical local Codex config

A typical local config shape looks like:

```toml
[mcp_servers.scraifall]
command = "uv"
args = ["run", "scraifall-mcp"]
cwd = "/absolute/path/to/scraifall"
```

Once configured, Codex can use the MCP tools to:

- search cards semantically or lexically
- retrieve card metadata
- retrieve local cached images
- run art concept search
- run image-to-image similarity search from a local file

## Recommended Codex project instruction

If this repository is used frequently inside Codex, the project instruction should include:

```text
Use the ScrAIFall MCP server for MTG card lookup, local image lookup, and art search before falling back to ad hoc repository inspection.
When ScrAIFall returns preferred_image_path values, render them in the reply when the user is asking about art or images.
For image-first requests, prefer a follow-up get_card_image call for the top hits when needed to make image rendering explicit and reliable.
When the user asks for transparency or demo/report detail, include the exact ScrAIFall MCP tool call that was used.
When relevant, also include the backend Python retrieval call and the original versus normalized query.
```

## Testing approach

The project tests the plain Python handler layer directly.

That is useful because it validates:

- response shapes
- readiness blocking
- default image-universe fallback
- friendly format errors
- absolute local image-path behavior

without needing a full MCP transport harness for every test.

The focused tests live in:

- `tests/test_mcp_server.py`

## Current limitations

This is a good v1 for a local demo, but it is intentionally limited.

### Not included yet

- remote HTTP MCP transport
- MCP resources/templates
- mutation tools
- live image downloads
- live index builds
- ChatGPT packaging or plugin wrapping
- richer explanation payloads for why one image result beat another

## Future extension path

Likely future directions are:

- richer result-explanation payloads for demo transparency
- support for MCP resources or saved prompts/templates
- a remote MCP wrapper if the project moves beyond same-machine use
- a ChatGPT-oriented packaging layer later if needed

## Practical takeaway

The current ScrAIFall MCP server is best understood as:

- a **local stdio tool server**
- that is **read-only**
- and wraps the **existing retrieval layer**
- while returning **absolute local cached image paths** for Codex-friendly image answers

That gives the project a clean Codex-native interface without changing the underlying architecture.
