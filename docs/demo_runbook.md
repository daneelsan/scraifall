# ScrAIFall Demo Runbook

This document is a detailed runbook for a **10–12 minute live demo** of ScrAIFall.
It is written for a course setting where the most important thing is not just that the system works, but that the audience can understand the **architecture**, the **interfaces**, and the **design decisions**.

This demo is built around four ideas:

1. ScrAIFall is a **local MTG retrieval system**, not just a web page.
2. The same retrieval core is reused across the **CLI**, **Python/notebooks**, **web UI**, and **MCP server**.
3. Text search and art search are intentionally separated because they use different data and indexes.
4. The system is explicit about **scope**, **readiness**, and **provenance**, which is valuable for a software course demo.

---

## 1. What the demo should communicate

By the end of the presentation, the audience should leave with these takeaways:

- the project solves a real retrieval problem over Magic: The Gathering data
- the architecture is modular and interface-agnostic
- the local storage split is deliberate:
  - card metadata in SQLite
  - cached images on disk
  - embeddings in ChromaDB
- semantic text search and semantic art search are different retrieval modes over different indexed assets
- the MCP server is not a gimmick; it exposes the same local backend to Codex through a structured tool layer

If time is short, prioritize those five ideas.

---

## 2. Demo story in one sentence

Use this as the opening frame:

> ScrAIFall is a local retrieval system for Magic: The Gathering that supports exact text search, semantic concept search, and art search over cached local images, while exposing the same backend through a web UI and an MCP server for Codex.

That sentence already gives you the full structure of the demo.

---

## 3. Recommended timing

| Segment | Time | Main point |
| --- | ---: | --- |
| Introduction and problem | 1:00 | What problem the project solves |
| Architecture and codebase | 2:00 | One retrieval core, several interfaces |
| Web text search | 2:00 | Literal and semantic text retrieval |
| Web art search | 2:00 | Local image retrieval over cached art |
| MCP / Codex demo | 3:30 | Tool-backed answers with provenance and images |
| Wrap-up | 1:00 | Tradeoffs, limits, and why the architecture matters |

Total: **11:30**

This timing is deliberate. The architecture and MCP parts are the most interesting for a course demo, so they get the most emphasis.

---

## 4. What to prepare before presenting

### 4.1 Required local state

Before the demo starts, make sure the following are already ready:

- synced local SQLite database
- semantic text index built
- image corpus cached for the chosen demo universe
- image index built for `art_crop`
- saved default image universe configured
- local web app runnable
- ScrAIFall MCP available from Codex

### 4.2 Pre-demo commands

Run these before the audience arrives:

```bash
uv run scraifall status
uv run scraifall serve --reload
```

If you want one final check that the UI and MCP are aligned, do a quick manual pass through:

- `/search`
- `/art-search`
- one Codex chat with ScrAIFall tools available

### 4.3 Windows and tabs to have open

Keep these ready in advance.

#### Editor / code window

- `/Users/daniels/git/scraifall/README.md`
- `/Users/daniels/git/scraifall/docs/architecture.md`
- `/Users/daniels/git/scraifall/src/mtg_card_intel/retrieval.py`
- `/Users/daniels/git/scraifall/src/mtg_card_intel/mcp_server.py`
- `/Users/daniels/git/scraifall/src/mtg_card_intel/cli.py`

#### Browser window

- local home page
- local `/search`
- local `/art-search`

#### Codex window

- one clean chat where ScrAIFall MCP is available

### 4.4 Suggested screen layout

A good live layout is:

- **left side:** editor with docs/code
- **right upper side:** browser with the web app
- **right lower side or separate monitor:** Codex with MCP

This helps visually reinforce the architecture: one repo, multiple interfaces.

---

## 5. Segment-by-segment script

## 5.1 Introduction and problem — about 1 minute

### What to show

Show the home page, then briefly show `README.md` or `docs/architecture.md`.

### What to say

Suggested version:

> The project started from a simple question: how can we search Magic cards locally in several ways, not only by exact words but also by concepts and by the content of the artwork? ScrAIFall answers that with one local system that supports exact text search, semantic text search, and semantic art search. The interesting part for this presentation is that the same retrieval backend is reused across the web app, notebooks, the CLI, and an MCP server that Codex can call directly.

### What the audience should understand here

- this is a retrieval problem, not only a frontend project
- the project is local-first
- the project has multiple interfaces by design

### Current limitation and future fix

- **Current limitation:** this opening can make the project sound broader than the live demo really is. The strongest part today is the local architecture and the clear separation of retrieval modes.
- **Future fix:** frame the introduction even more tightly around one claim: local MTG retrieval with explicit scope, then support that claim with one strong example per interface.

### Transition line

> To understand the rest of the demo, the key thing to see first is the architecture.

---

## 5.2 Architecture and codebase — about 2 minutes

### What to show

Open `/Users/daniels/git/scraifall/docs/architecture.md` and point to the main diagrams.

Then jump quickly to:

- `/Users/daniels/git/scraifall/src/mtg_card_intel/retrieval.py`
- `/Users/daniels/git/scraifall/src/mtg_card_intel/mcp_server.py`
- `/Users/daniels/git/scraifall/src/mtg_card_intel/cli.py`

### What to say

Suggested version:

> The storage model is intentionally split. Card metadata goes to SQLite. Cached image files stay on disk. Embeddings live in ChromaDB. That keeps each layer simple and avoids forcing images into the relational database.

> The central module is the retrieval layer. This is important because the web app and the MCP server are not implementing independent search logic. They both call the same local retrieval functions. So when we add a feature like art search or MTG lingo normalization, it can be reused across interfaces instead of being reimplemented.

> Architecturally, that is the core of the project: one retrieval engine, several surfaces.

### Codebase points worth naming explicitly

- `retrieval.py` contains the shared search logic
- `cli.py` exposes setup and status workflows for local development
- `mcp_server.py` exposes the same backend through read-only tools for Codex
- web routes are intentionally thin compared with the retrieval layer

### What not to do here

Do not start reading functions line by line. The goal is to show structure, not implementation detail.

### Current limitation and future fix

- **Current limitation:** the storage split is easy to explain, but it also means freshness and consistency are coordinated by application logic across SQLite, image files, and vector indexes.
- **Future fix:** strengthen the operational layer with clearer manifests, rebuild bookkeeping, and tighter readiness metadata for each indexed asset.

### Transition line

> Once that architecture is clear, the rest of the demo is really just different ways of touching the same backend.

---

## 5.3 Web demo: literal and semantic text search — about 2 minutes

Go to the normal search page.

### Part A — literal Oracle search

#### Query

Use:

```text
destroy target creature
```

#### What to say

> This is the simplest retrieval path. We are doing literal text search over the local card corpus. There is no interpretation step here. If those exact words appear in Oracle text, the card can match.

#### What to point out

- results are lexical and direct
- this is useful for exact rules text lookup
- it is different from concept search

### Part B — semantic text search

#### Query options

Use one of these:

```text
blink creatures
```

```text
good mana dorks
```

```text
loot cards
```

In the current web UI, the MTG slang option is enabled by default for semantic search.

For the live web demo, the cleanest shortlist is `blink creatures`, `good mana dorks`, and `loot cards`.

#### What to say

> This is semantic search rather than literal matching. So the system is not looking only for the exact phrase. It is comparing the query against vectorized card text representations.

> On top of that, we added a first lingo-normalization layer for MTG vocabulary. That means terms like “blink” or “mana dork” can be rewritten into a more useful semantic query before retrieval, while still keeping the original query visible for debugging and evaluation.

#### What to point out

- this is not exact rules text search anymore
- it is more flexible, but also less deterministic
- the system can expose the interpreted/normalized query when needed

### Micro-summary to say out loud

> So even in the web UI, we already see two very different retrieval modes: exact lexical retrieval and semantic concept retrieval.

### Current limitation and future fix

- **Current limitation:** semantic text search still works best on a curated set of MTG slang queries. Broader paraphrases remain noisy.
- **Future fix:** add stronger hybrid retrieval and reranking so semantic search can combine embeddings, lexical expansions, and evaluation-driven heuristics instead of relying mostly on query-side normalization.

### Transition line

> The next step is the more unusual part of the project: semantic retrieval over card art.

---

## 5.4 Web demo: art concept search — about 2 minutes

Go to `/art-search`.

### Recommended safe prompts

Use one of these first:

```text
cat in the art
```

```text
angel with wings
```

```text
lightning in the sky
```

If you want a more expressive example, use:

```text
the world is ending
```

### What to say

> This page is separate from the normal card search on purpose. The backend is still shared, but the retrieval basis is different. Here we are searching a local image index built from cached art crops.

> Another important design choice is that this search is intentionally scoped. It does not download or embed images on demand. It works only over the sets whose images were cached locally and indexed before the demo.

> That is why readiness and set scope are explicit in the UI. From an engineering perspective, it is better to block and explain the state than to silently pretend the system searched all available Magic artwork.

### What to point out on screen

- dedicated page instead of mixing text and art controls together
- image-first result layout
- local-scope guidance
- explicit readiness behavior

### Useful sentence if results are good

> What matters here is not only that the visual result is interesting. What matters is that it is happening locally over a scoped corpus with a visible index state.

### Useful sentence if results are imperfect

> Because this is image retrieval over a local scoped corpus, some results can be approximate. That is expected. The important thing is that the system makes the corpus boundary and ranking basis explicit.

### Current limitation and future fix

- **Current limitation:** art search quality is only as good as the cached universe prepared before the demo. A good prompt can still miss obvious cards if those sets were not cached or indexed.
- **Future fix:** expand cached coverage, improve corpus reporting by set, and combine visual retrieval with lightweight metadata filters so art search stays image-first but becomes easier to control.

### Transition line

> Up to this point, we have used the browser. The last part shows the same system exposed through MCP to Codex.

---

## 5.5 MCP / Codex demo — about 3.5 minutes

This is the most valuable part if you want to emphasize architecture and extensibility.

### Goal of this segment

Show that:

- Codex is not scraping the repo or guessing behavior
- Codex is using a **real tool interface**
- the tool interface exposes **structured queries**, **local image paths**, and **provenance**

### Step 1 — readiness check

#### Prompt

```text
Use ScrAIFall to show the current local demo readiness status.
```

#### What to say

> Before live use, I can ask the MCP server for the system state. This is useful because the project distinguishes between database readiness, text-index readiness, image-universe readiness, and image-index readiness.

> In other words, the system knows when it is ready for semantic text search and when it is ready for art search.

#### What to point out

- local database exists
- text index fresh
- image universe defined
- image index fresh

### Step 2 — structured semantic text query

#### Prompt

```text
Use ScrAIFall to find good mana dorks with mana value 3 or less.
```

#### What to say

> Here Codex is not just sending free text into a generic search box. The MCP tool supports a primary query mode plus structured MTG filters. So this request can be decomposed into a semantic query plus a mana-value bound.

> That is one reason MCP is interesting here. It gives us a clean contract between the language interface and the retrieval backend.

#### What to point out

- exact tool call shown in provenance
- backend Python call shown too
- filters visible in the provenance block
- semantic normalization visible if applied

### Step 3 — image-first art query

#### Prompt options

Use one of these:

```text
Use ScrAIFall to find 6 cards with cats in the art and render the cached images.
```

```text
Use ScrAIFall to find 6 cards where the art feels like the world is ending, and render the cached images.
```

```text
Use ScrAIFall to find people eating food in the art, but only red cards. Render the cached images.
```

#### What to say

> This is the same art-retrieval capability as the web page, but exposed through an MCP tool. Because the server returns local image paths, Codex can render the cached images directly in the chat.

> For the course demo, the important part is that the answer also includes provenance: the tool call, the backend retrieval call, the retrieval basis, and the effective set scope.

#### What to point out

- image-first answer
- local cached images, not remote fetches
- exact call used
- explicit image universe / set scope

### Optional Step 4 — image-to-image retrieval

Only do this if you already have a JPG or PNG ready.

#### Prompt

```text
Use ScrAIFall to find similar art from /absolute/path/to/reference.jpg and render the best cached matches.
```

#### What to say

> This uses a local reference image instead of text. It goes through a different MCP tool, but still uses the same local image corpus and index.

#### When to skip it

Skip if you are short on time or if the prepared reference image is not reliable.

### Current limitation and future fix

- **Current limitation:** the MCP demo is strong, but part of the final presentation still depends on the client following the intended response pattern. Good defaults help, but they do not fully guarantee image-first or provenance-rich answers in every chat.
- **Future fix:** push more presentation intent into the MCP contract itself with richer response schemas, reusable demo templates, and stronger client-facing guidance for image and provenance rendering.

### Micro-summary to say out loud

> The MCP layer matters because it turns ScrAIFall into a reusable local tool system. The architecture is now usable not only through a browser, but also through a tool-calling client like Codex.

---

## 5.6 Wrap-up — about 1 minute

### What to say

Suggested version:

> To close, the main achievement here is not only a set of search features. It is the architecture behind them. ScrAIFall keeps metadata, images, and embeddings in separate layers, centralizes retrieval logic, and exposes that logic through several interfaces: CLI, notebooks, web, and MCP. That makes the system easier to explain, test, and extend.

> The project also has clear limits. Art retrieval depends on the local cached corpus and image index. Semantic quality can still improve. And the MCP server is intentionally read-only. But these limits are explicit, which is also part of the design.

### Final sentence

> So the project is already a solid local retrieval architecture, and it gives us a clear base for future work on retrieval quality, corpus expansion, and interface design.

### Current limitation and future fix

- **Current limitation:** the project is most mature as a well-structured local demo system, not yet as a complete production search product.
- **Future fix:** keep the architecture stable, then improve each surface independently: better semantic evaluation for text, broader cached coverage for art, and more robust tool-driven presentation for MCP.

---

## 6. Exact demo prompts

## 6.1 Web prompts

### Literal Oracle search

```text
destroy target creature
```

### Literal name search

```text
lightning bolt
```

### Semantic concept search

```text
good mana dorks
```

### Semantic concept search with MTG lingo

```text
blink creatures
```

### Semantic concept search, second stable option

```text
loot cards
```

### Art concept search

```text
cat in the art
```

### Art concept search, safer visual concept

```text
angel with wings
```

### Art concept search, expressive mood prompt

```text
the world is ending
```

## 6.2 Codex / MCP prompts

### Readiness

```text
Use ScrAIFall to show the current local demo readiness status.
```

### Semantic text with filters

```text
Use ScrAIFall to find good mana dorks with mana value 3 or less.
```

### Art search with rendered images

```text
Use ScrAIFall to find 6 cards with cats in the art and render the cached images.
```

### Art search with metadata filter

```text
Use ScrAIFall to find people eating food in the art, but only red cards. Render the cached images.
```

### Image-to-image

```text
Use ScrAIFall to find similar art from /absolute/path/to/reference.jpg and render the best cached matches.
```

---

## 7. Safe backup prompts

If a query feels weak during the live session, use one of these.

### Backup semantic text prompts

- `mana dorks`
- `graveyard reanimation`
- `discard then draw`
- `single target removal`

### Backup art prompts

- `lotus flower`
- `angel with wings`
- `lightning in the sky`
- `forest landscape`
- `island surrounded by water`

These are easier to judge visually and are better fallback material than abstract mood prompts.

---

## 8. What to emphasize verbally

These are the ideas worth repeating more than once.

### 8.1 One backend, several interfaces

Say this explicitly. It is one of the clearest architecture wins in the project.

### 8.2 Local scope is intentional

Do not present the scoped image universe as a weakness only. Present it as a design decision:

> We wanted reproducible local retrieval rather than pretending to search remote resources on demand.

### 8.3 Provenance is part of the product

For this project, provenance is not just debugging output.
It is part of the value of the system because it lets the audience inspect how the result was generated.

### 8.4 MCP is a real interface layer

The MCP server is not a wrapper over the browser. It is another interface over the same retrieval backend.

---

## 9. What not to over-explain

To keep the demo sharp, avoid spending too much time on:

- dependency installation
- frontend styling details
- long benchmark tables
- line-by-line code walkthroughs
- every CLI subcommand
- debugging edge cases live

If someone asks, those can go to Q&A.

---

## 10. Live failure plan

### If the web app is awkward

Move faster to:

- `/Users/daniels/git/scraifall/docs/architecture.md`
- Codex + MCP demo

### If a semantic query is weak

Say:

> Semantic retrieval is approximate, so I will switch to a safer example that is easier to evaluate quickly.

Then use a backup prompt.

### If an art query is weak

Switch to:

- `angel with wings`
- `lotus flower`
- `lightning in the sky`

### If MCP readiness reports a problem

Use it as part of the demo:

> This is actually useful, because the system is making local state visible instead of failing silently.

### If image-to-image is unstable

Skip it without apology.

The demo still has a complete story with:

- exact text search
- semantic text search
- art concept search
- MCP provenance

---

## 11. Presenter checklist

Use this checklist immediately before the presentation.

- `uv run scraifall status` shows healthy state
- local app is running
- `/search` is open and ready
- `/art-search` is open and ready
- Codex chat can call ScrAIFall
- one semantic text prompt already tested
- one safe art prompt already tested
- one backup art prompt ready
- optional JPG/PNG reference image ready
- `/Users/daniels/git/scraifall/docs/architecture.md` already open
- `/Users/daniels/git/scraifall/src/mtg_card_intel/retrieval.py` ready to show
- `/Users/daniels/git/scraifall/src/mtg_card_intel/mcp_server.py` ready to show

---

## 12. Optional Q&A topics

If the presentation ends early or someone asks for more technical depth, these are good follow-ups:

- why SQLite, ChromaDB, and filesystem storage are separated
- why art search uses cached `art_crop` images
- how MTG slang normalization works for semantic text search
- why the MCP server is read-only
- how the saved image universe affects reproducibility
- how image search and text search differ in ranking basis
- why provenance is shown by default in the MCP experience

---

## 13. Related documents

Use this runbook together with:

- `/Users/daniels/git/scraifall/docs/architecture.md`
- `/Users/daniels/git/scraifall/docs/design_document_es.md`
- `/Users/daniels/git/scraifall/docs/mcp_server.md`
- `/Users/daniels/git/scraifall/docs/mcp_demo_prompts.md`

This document is the practical demo layer. The others provide the deeper architecture and design explanation.
