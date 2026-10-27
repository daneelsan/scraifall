"""Runtime configuration helpers for local data paths and defaults."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

PACKAGE_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DATA_DIR = PACKAGE_ROOT / "data"
DEFAULT_BULK_MANIFEST_URL = "https://api.scryfall.com/bulk-data"
DEFAULT_TEXT_COLLECTION = "text_cards"
DEFAULT_ART_COLLECTION = "art_images"
DEFAULT_LOCAL_IMAGE_EMBEDDING_MODEL = "openai/clip-vit-base-patch32"


@dataclass(slots=True)
class Settings:
    """Container for project paths, remote endpoints, and runtime defaults."""

    project_root: Path = PACKAGE_ROOT
    data_dir: Path = DEFAULT_DATA_DIR
    raw_dir: Path = DEFAULT_DATA_DIR / "raw"
    images_dir: Path = DEFAULT_DATA_DIR / "images"
    chroma_dir: Path = DEFAULT_DATA_DIR / "chroma"
    database_path: Path = DEFAULT_DATA_DIR / "mtg_cards.sqlite3"
    benchmark_path: Path = DEFAULT_DATA_DIR / "benchmarks" / "example_queries.json"
    bulk_manifest_url: str = DEFAULT_BULK_MANIFEST_URL
    default_bulk_type: str = "default_cards"
    default_image_version: str = "art_crop"
    stored_image_versions: tuple[str, ...] = field(default_factory=lambda: ("normal", "art_crop"))
    semantic_score_threshold: float = 0.30
    image_score_threshold: float = 0.20
    local_image_embedding_model: str = DEFAULT_LOCAL_IMAGE_EMBEDDING_MODEL
    text_collection_name: str = DEFAULT_TEXT_COLLECTION
    art_collection_name: str = DEFAULT_ART_COLLECTION
    http_timeout_seconds: int = 60
    user_agent: str = "mtg-card-intel/0.1"

    def ensure_directories(self) -> None:
        """Create the configured local data directories if they are missing."""

        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.raw_dir.mkdir(parents=True, exist_ok=True)
        self.images_dir.mkdir(parents=True, exist_ok=True)
        self.chroma_dir.mkdir(parents=True, exist_ok=True)
        self.benchmark_path.parent.mkdir(parents=True, exist_ok=True)


_SETTINGS: Settings | None = None


def get_settings() -> Settings:
    """Return the active global settings object, creating it if needed."""

    global _SETTINGS
    if _SETTINGS is None:
        base = Path(os.environ.get("MTG_CARD_INTEL_DATA_DIR", DEFAULT_DATA_DIR))
        _SETTINGS = Settings(
            data_dir=base,
            raw_dir=base / "raw",
            images_dir=base / "images",
            chroma_dir=base / "chroma",
            database_path=base / "mtg_cards.sqlite3",
            benchmark_path=base / "benchmarks" / "example_queries.json",
        )
        _SETTINGS.ensure_directories()
    return _SETTINGS


def configure_settings(settings: Settings) -> Settings:
    """Install a caller-provided settings object as the active configuration."""

    global _SETTINGS
    settings.ensure_directories()
    _SETTINGS = settings
    return settings
