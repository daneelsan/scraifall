"""Runtime configuration helpers for local data paths and defaults."""

from __future__ import annotations

import os
import json
from dataclasses import dataclass, field
from pathlib import Path

PACKAGE_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DATA_DIR = PACKAGE_ROOT / "data"
DEFAULT_BULK_MANIFEST_URL = "https://api.scryfall.com/bulk-data"
DEFAULT_TEXT_COLLECTION = "text_cards"
DEFAULT_ART_COLLECTION = "art_images"
DEFAULT_LOCAL_IMAGE_EMBEDDING_MODEL = "openai/clip-vit-base-patch32"


def _normalize_set_codes(values: list[str] | tuple[str, ...] | None) -> tuple[str, ...]:
    """Return lowercase deduplicated set codes preserving first-seen order."""

    normalized: list[str] = []
    seen: set[str] = set()
    for raw_value in values or ():
        value = str(raw_value).strip().lower()
        if not value or value in seen:
            continue
        seen.add(value)
        normalized.append(value)
    return tuple(normalized)


def _load_project_settings(path: Path) -> dict[str, object]:
    """Load persisted project-level settings from disk when present."""

    if not path.exists():
        return {}
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    if not isinstance(payload, dict):
        return {}
    return payload


def _resolve_default_image_sets(
    project_settings_path: Path,
    *,
    fallback: tuple[str, ...] = (),
) -> tuple[str, ...]:
    """Resolve the active default image universe from env, disk, or a fallback."""

    env_default_sets = os.environ.get("MTG_CARD_INTEL_DEFAULT_IMAGE_SETS", "")
    if env_default_sets.strip():
        return _normalize_set_codes(env_default_sets.split(","))

    project_settings = _load_project_settings(project_settings_path)
    if "default_image_sets" in project_settings:
        return _normalize_set_codes(project_settings.get("default_image_sets", []))

    return _normalize_set_codes(fallback)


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
    project_settings_path: Path = DEFAULT_DATA_DIR / "scraifall_settings.json"
    bulk_manifest_url: str = DEFAULT_BULK_MANIFEST_URL
    default_bulk_type: str = "default_cards"
    default_image_version: str = "art_crop"
    stored_image_versions: tuple[str, ...] = field(default_factory=lambda: ("normal", "art_crop"))
    semantic_score_threshold: float = 0.30
    image_score_threshold: float = 0.20
    local_image_embedding_model: str = DEFAULT_LOCAL_IMAGE_EMBEDDING_MODEL
    text_collection_name: str = DEFAULT_TEXT_COLLECTION
    art_collection_name: str = DEFAULT_ART_COLLECTION
    default_image_sets: tuple[str, ...] = field(default_factory=tuple)
    http_timeout_seconds: int = 60
    user_agent: str = "mtg-card-intel/0.1"

    def ensure_directories(self) -> None:
        """Create the configured local data directories if they are missing."""

        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.raw_dir.mkdir(parents=True, exist_ok=True)
        self.images_dir.mkdir(parents=True, exist_ok=True)
        self.chroma_dir.mkdir(parents=True, exist_ok=True)
        self.benchmark_path.parent.mkdir(parents=True, exist_ok=True)
        self.project_settings_path.parent.mkdir(parents=True, exist_ok=True)
        self.default_image_sets = _normalize_set_codes(self.default_image_sets)


_SETTINGS: Settings | None = None


def get_settings() -> Settings:
    """Return the active global settings object, creating it if needed."""

    global _SETTINGS
    if _SETTINGS is None:
        base = Path(os.environ.get("MTG_CARD_INTEL_DATA_DIR", DEFAULT_DATA_DIR))
        project_settings_path = base / "scraifall_settings.json"
        _SETTINGS = Settings(
            data_dir=base,
            raw_dir=base / "raw",
            images_dir=base / "images",
            chroma_dir=base / "chroma",
            database_path=base / "mtg_cards.sqlite3",
            benchmark_path=base / "benchmarks" / "example_queries.json",
            project_settings_path=project_settings_path,
            default_image_sets=_resolve_default_image_sets(project_settings_path),
        )
        _SETTINGS.ensure_directories()
    else:
        _SETTINGS.default_image_sets = _resolve_default_image_sets(
            _SETTINGS.project_settings_path,
            fallback=_SETTINGS.default_image_sets,
        )
    return _SETTINGS


def configure_settings(settings: Settings) -> Settings:
    """Install a caller-provided settings object as the active configuration."""

    global _SETTINGS
    settings.ensure_directories()
    _SETTINGS = settings
    return settings


def persist_default_image_sets(
    set_codes: list[str] | tuple[str, ...],
    *,
    settings: Settings | None = None,
) -> Settings:
    """Persist the project-level default image universe and update active settings."""

    active_settings = settings or get_settings()
    active_settings.default_image_sets = _normalize_set_codes(set_codes)
    active_settings.ensure_directories()
    payload = _load_project_settings(active_settings.project_settings_path)
    payload["default_image_sets"] = list(active_settings.default_image_sets)
    active_settings.project_settings_path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    global _SETTINGS
    _SETTINGS = active_settings
    return active_settings
