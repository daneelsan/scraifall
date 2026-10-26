"""Top-level public API for the MTG card intelligence package."""

from .config import Settings, configure_settings, get_settings
from .embeddings import (
    EmbeddingProvider,
    LocalEmbeddingProvider,
    RemoteEmbeddingProvider,
)
from .ingest import cache_images, sync_bulk_data
from .retrieval import (
    build_text_index,
    ensure_text_index,
    find_card_by_name,
    find_cards,
    find_cards_by_art_tag,
    find_cards_by_image_query,
)
from .types import CardMatch, CardRecord, ImageCacheReport, IndexReport, SyncReport

__all__ = [
    "CardMatch",
    "CardRecord",
    "EmbeddingProvider",
    "ensure_text_index",
    "ImageCacheReport",
    "IndexReport",
    "LocalEmbeddingProvider",
    "RemoteEmbeddingProvider",
    "Settings",
    "SyncReport",
    "build_text_index",
    "cache_images",
    "configure_settings",
    "find_card_by_name",
    "find_cards",
    "find_cards_by_art_tag",
    "find_cards_by_image_query",
    "get_settings",
    "sync_bulk_data",
]
