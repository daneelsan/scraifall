"""Helpers for tracking whether the semantic text index is fresh or stale."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from .config import Settings, get_settings

STATE_FILE_NAME = "text_index_state.json"


def utcnow_iso() -> str:
    """Return the current UTC timestamp in ISO-8601 format."""

    return datetime.now(tz=UTC).replace(microsecond=0).isoformat()


def get_text_index_state_path(settings: Settings | None = None) -> Path:
    """Return the JSON file used to persist text-index state metadata."""

    settings = settings or get_settings()
    return settings.data_dir / STATE_FILE_NAME


def read_text_index_state(settings: Settings | None = None) -> dict[str, Any] | None:
    """Load persisted text-index state, or return ``None`` when missing."""

    path = get_text_index_state_path(settings)
    if not path.exists():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def write_text_index_state(payload: dict[str, Any], settings: Settings | None = None) -> Path:
    """Write a text-index state payload to disk and return its path."""

    settings = settings or get_settings()
    path = get_text_index_state_path(settings)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return path


def mark_text_index_stale(
    *,
    bulk_type: str,
    source_run_id: int | None,
    bulk_updated_at: str | None,
    reason: str,
    settings: Settings | None = None,
) -> Path:
    """Persist metadata indicating that the semantic index needs rebuilding."""

    settings = settings or get_settings()
    return write_text_index_state(
        {
            "status": "stale",
            "collection_name": settings.text_collection_name,
            "bulk_type": bulk_type,
            "bulk_updated_at": bulk_updated_at,
            "source_run_id": source_run_id,
            "reason": reason,
            "updated_at": utcnow_iso(),
        },
        settings=settings,
    )


def mark_text_index_fresh(
    *,
    provider: str,
    indexed_count: int,
    source_run_id: int | None,
    bulk_type: str,
    bulk_updated_at: str | None,
    settings: Settings | None = None,
) -> Path:
    """Persist metadata indicating that the semantic index matches SQLite."""

    settings = settings or get_settings()
    return write_text_index_state(
        {
            "status": "fresh",
            "collection_name": settings.text_collection_name,
            "provider": provider,
            "indexed_count": indexed_count,
            "bulk_type": bulk_type,
            "bulk_updated_at": bulk_updated_at,
            "source_run_id": source_run_id,
            "updated_at": utcnow_iso(),
        },
        settings=settings,
    )
