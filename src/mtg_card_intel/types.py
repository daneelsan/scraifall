"""Dataclasses used by the public MTG card intelligence API."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


@dataclass(slots=True)
class SyncReport:
    """Summary of a bulk-sync operation and its downstream side effects."""

    bulk_type: str
    status: str
    row_count: int
    local_path: Path | None = None
    download_uri: str | None = None
    updated_at: str | None = None
    skipped: bool = False
    run_id: int | None = None
    message: str | None = None
    downloaded: bool = False
    rebuilt_database: bool = False
    semantic_index_stale: bool = False


@dataclass(slots=True)
class ImageCacheReport:
    """Summary of a local image-cache download run."""

    requested: int
    downloaded: int
    skipped: int
    failed: int
    image_version: str


@dataclass(slots=True)
class ImageCacheSummary:
    """Coverage summary for the locally cached image corpus."""

    set_codes: list[str] = field(default_factory=list)
    total_cards: int = 0
    cached_cards_by_version: dict[str, int] = field(default_factory=dict)


@dataclass(slots=True)
class IndexReport:
    """Summary of a semantic indexing run."""

    provider: str
    collection_name: str
    indexed_count: int
    rebuilt: bool = False


@dataclass(slots=True)
class CardRecord:
    """Normalized local representation of a Scryfall card record."""

    scryfall_id: str
    oracle_id: str | None
    name: str
    mana_cost: str | None
    cmc: float | None
    type_line: str | None
    oracle_text: str | None
    colors: list[str] = field(default_factory=list)
    color_identity: list[str] = field(default_factory=list)
    keywords: list[str] = field(default_factory=list)
    legalities: dict[str, str] = field(default_factory=dict)
    set_code: str | None = None
    collector_number: str | None = None
    rarity: str | None = None
    layout: str | None = None
    image_status: str | None = None
    released_at: str | None = None
    flavor_text: str | None = None
    has_image: bool = False
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class CardMatch:
    """Scored retrieval result for a card query."""

    card: CardRecord
    score: float
    mode: str
    explanation: str | None = None


@dataclass(frozen=True, slots=True)
class LingoEntry:
    """One MTG lingo concept group used for semantic query normalization."""

    concept_id: str
    canonical_label: str
    aliases: tuple[str, ...]
    semantic_expansion: str
    lexical_expansions: tuple[str, ...] = ()
    strength: str = "medium"
    enabled: bool = True
    notes: str = ""


@dataclass(slots=True)
class NormalizedQuery:
    """Normalized semantic-query payload derived from MTG lingo concepts."""

    original_query: str
    detected_concepts: list[str] = field(default_factory=list)
    normalized_query: str = ""
    semantic_query: str = ""
    lexical_expansions: list[str] = field(default_factory=list)
    debug_notes: list[str] = field(default_factory=list)
