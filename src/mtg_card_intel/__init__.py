"""Top-level public API for the MTG card intelligence package."""

from .config import Settings, configure_settings, get_settings
from .embeddings import (
    EmbeddingProvider,
    ImageEmbeddingProvider,
    LocalEmbeddingProvider,
    LocalImageEmbeddingProvider,
    RemoteEmbeddingProvider,
)
from .ingest import cache_image_corpus, cache_images, get_image_cache_summary, sync_bulk_data
from .lingo import get_mtg_lingo_entries, normalize_mtg_query
from .retrieval import (
    build_text_index,
    build_image_index,
    ensure_image_index,
    ensure_text_index,
    find_card_by_name,
    find_cards,
    find_cards_by_art_tag,
    find_cards_by_image_query,
    find_cards_by_similar_image,
    find_similar_card_art,
)
from .types import (
    CardMatch,
    CardRecord,
    ImageCacheReport,
    ImageCacheSummary,
    IndexReport,
    LingoEntry,
    NormalizedQuery,
    SyncReport,
)
from .web import create_app as create_web_app

__all__ = [
    "CardMatch",
    "CardRecord",
    "EmbeddingProvider",
    "ImageEmbeddingProvider",
    "ensure_text_index",
    "ensure_image_index",
    "ImageCacheSummary",
    "ImageCacheReport",
    "IndexReport",
    "LocalEmbeddingProvider",
    "LocalImageEmbeddingProvider",
    "LingoEntry",
    "NormalizedQuery",
    "RemoteEmbeddingProvider",
    "Settings",
    "SyncReport",
    "build_text_index",
    "build_image_index",
    "cache_image_corpus",
    "cache_images",
    "configure_settings",
    "create_web_app",
    "find_card_by_name",
    "find_cards",
    "find_cards_by_art_tag",
    "find_cards_by_image_query",
    "find_cards_by_similar_image",
    "find_similar_card_art",
    "get_image_cache_summary",
    "get_mtg_lingo_entries",
    "get_settings",
    "normalize_mtg_query",
    "sync_bulk_data",
]
