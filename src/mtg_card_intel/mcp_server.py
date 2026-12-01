"""Local read-only MCP server for ScrAIFall retrieval workflows."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .cli import (
    _image_cache_status_payload as _cli_image_cache_status_payload,
    _image_index_status_payload as _cli_image_index_status_payload,
    _text_index_status_payload as _cli_text_index_status_payload,
)
from .config import Settings, get_settings
from .embeddings import (
    get_embedding_runtime_status,
    get_image_embedding_runtime_status,
    resolve_cached_image_path,
)
from .index_state import read_text_index_state
from .lingo import normalize_mtg_query
from .retrieval import (
    _resolve_covering_image_index_run,
    find_cards as find_cards_impl,
    find_cards_by_image_query as find_cards_by_image_query_impl,
    find_cards_by_similar_image as find_cards_by_similar_image_impl,
    find_similar_card_art as find_similar_card_art_impl,
)
from .storage import SQLiteStore, connect
from .types import CardMatch, CardRecord

SUPPORTED_IMAGE_VARIANTS = ("normal", "art_crop")
SUPPORTED_COLOR_CODES = ("W", "U", "B", "R", "G")
MAX_TOP_K = 20


def _coerce_set_codes(set_codes: str | list[str] | tuple[str, ...] | None) -> list[str]:
    """Normalize optional set-code input into lowercase unique values."""

    if set_codes is None:
        return []
    raw_values = [set_codes] if isinstance(set_codes, str) else list(set_codes)
    normalized: list[str] = []
    seen: set[str] = set()
    for raw_value in raw_values:
        for piece in str(raw_value).split(","):
            value = piece.strip().lower()
            if not value or value in seen:
                continue
            seen.add(value)
            normalized.append(value)
    return normalized


def _coerce_top_k(top_k: int | None, *, default: int) -> int:
    """Clamp the requested result count to a small interactive range."""

    if top_k is None:
        return default
    return max(1, min(int(top_k), MAX_TOP_K))


def _coerce_variant(variant: str | None) -> str | None:
    """Validate one requested cached-image variant when provided."""

    if variant is None:
        return None
    normalized = str(variant).strip().lower()
    if normalized not in SUPPORTED_IMAGE_VARIANTS:
        raise ValueError("Unsupported image variant. Use 'normal' or 'art_crop'.")
    return normalized


def _coerce_color_filter(
    values: str | list[str] | tuple[str, ...] | None,
    *,
    field_name: str,
) -> list[str]:
    """Normalize one optional MTG color filter into uppercase unique values."""

    if values is None:
        return []
    raw_values = [values] if isinstance(values, str) else list(values)
    normalized: list[str] = []
    seen: set[str] = set()
    for raw_value in raw_values:
        for piece in str(raw_value).split(","):
            value = piece.strip().upper()
            if not value:
                continue
            if value not in SUPPORTED_COLOR_CODES:
                allowed = ", ".join(SUPPORTED_COLOR_CODES)
                raise ValueError(
                    f"Unsupported {field_name} value {value!r}. Use only {allowed}."
                )
            if value in seen:
                continue
            seen.add(value)
            normalized.append(value)
    return normalized


def _validate_mana_value_filters(
    *,
    mana_value: int | float | None,
    mana_value_min: int | float | None,
    mana_value_max: int | float | None,
) -> None:
    """Validate the supported mana-value filter combinations."""

    if mana_value is not None and (mana_value_min is not None or mana_value_max is not None):
        raise ValueError(
            "Provide either mana_value or mana_value_min/mana_value_max, not both."
        )
    if (
        mana_value_min is not None
        and mana_value_max is not None
        and mana_value_min > mana_value_max
    ):
        raise ValueError("mana_value_min cannot be greater than mana_value_max.")


def _format_set_scope(set_codes: list[str]) -> str:
    """Render a small human-facing scope label."""

    if not set_codes:
        return "all cards"
    return ",".join(code.upper() for code in set_codes)


def _render_call(function_name: str, **kwargs: Any) -> str:
    """Render one reproducible call string for provenance output."""

    parts = [f"{key}={value!r}" for key, value in kwargs.items()]
    return f"{function_name}({', '.join(parts)})"


def _text_retrieval_basis(mode: str) -> str:
    """Return a concise description of the text retrieval basis."""

    if mode == "name":
        return "local SQLite text/name retrieval over all synced cards"
    if mode == "oracle":
        return "local SQLite lexical Oracle-text retrieval over all synced cards"
    return "local semantic text retrieval over indexed composite card text"


def _image_retrieval_basis(mode: str) -> str:
    """Return a concise description of the image retrieval basis."""

    if mode == "art_concept":
        return "local cached art_crop image corpus with local text-to-image embeddings"
    return "local cached art_crop image corpus with local image-to-image embeddings"


def _with_provenance(
    query_info: dict[str, Any],
    *,
    mcp_tool_name: str,
    mcp_tool_call: str,
    backend_python_call: str,
    retrieval_basis: str,
    original_query: str | None = None,
    normalized_query: str | None = None,
    effective_query: str | None = None,
    effective_set_codes: list[str] | None = None,
    effective_colors: list[str] | None = None,
    effective_color_identity: list[str] | None = None,
    effective_mana_value: int | float | None = None,
    effective_mana_value_min: int | float | None = None,
    effective_mana_value_max: int | float | None = None,
) -> dict[str, Any]:
    """Attach a standard provenance block to query info."""

    enriched = dict(query_info)
    enriched.update(
        {
            "mcp_tool_name": mcp_tool_name,
            "mcp_tool_call": mcp_tool_call,
            "backend_python_call": backend_python_call,
            "retrieval_basis": retrieval_basis,
            "original_query": original_query,
            "normalized_query": normalized_query,
            "effective_query": effective_query,
            "effective_set_codes": list(effective_set_codes or []),
            "effective_colors": list(effective_colors or []),
            "effective_color_identity": list(effective_color_identity or []),
            "effective_mana_value": effective_mana_value,
            "effective_mana_value_min": effective_mana_value_min,
            "effective_mana_value_max": effective_mana_value_max,
        }
    )
    return enriched


def _database_blocked_payload(settings: Settings) -> dict[str, Any]:
    """Return a standard blocked payload for a missing local SQLite corpus."""

    return {
        "status": "blocked",
        "message": ("The local SQLite corpus is missing. Run `uv run scraifall sync` first."),
        "database_path": str(settings.database_path),
    }


def _open_store(settings: Settings) -> SQLiteStore:
    """Return an initialized store once the local SQLite file exists."""

    store = SQLiteStore(settings.database_path)
    store.initialize()
    return store


def _absolute_cached_path(local_path: str | Path | None) -> str | None:
    """Resolve one cached image row into an existing absolute local path."""

    resolved = resolve_cached_image_path(local_path)
    if not resolved:
        return None
    resolved_path = Path(resolved)
    if not resolved_path.exists():
        return None
    return str(resolved_path.resolve())


def _fetch_image_paths_by_variant(
    store: SQLiteStore,
    card_ids: list[str],
    *,
    image_versions: tuple[str, ...] = SUPPORTED_IMAGE_VARIANTS,
) -> dict[str, dict[str, str]]:
    """Return cached absolute image paths keyed by card and image variant."""

    if not card_ids:
        return {}

    placeholders = ", ".join("?" for _ in card_ids)
    version_placeholders = ", ".join("?" for _ in image_versions)
    sql = f"""
        SELECT card_id, image_version, local_path
        FROM images
        WHERE card_id IN ({placeholders})
          AND image_version IN ({version_placeholders})
          AND status = 'downloaded'
          AND local_path IS NOT NULL
        ORDER BY card_id, face_index, image_id
    """
    params = [*card_ids, *image_versions]
    paths_by_card: dict[str, dict[str, str]] = {card_id: {} for card_id in card_ids}
    with connect(store.db_path) as conn:
        rows = conn.execute(sql, params).fetchall()
    for row in rows:
        card_paths = paths_by_card.setdefault(row["card_id"], {})
        version = row["image_version"]
        if version in card_paths:
            continue
        absolute_path = _absolute_cached_path(row["local_path"])
        if absolute_path:
            card_paths[version] = absolute_path
    return paths_by_card


def _preferred_image_path(
    image_paths: dict[str, str],
    *,
    preferred_versions: tuple[str, ...],
) -> str | None:
    """Return the first available cached path from a variant preference order."""

    for version in preferred_versions:
        if version in image_paths:
            return image_paths[version]
    return None


def _serialize_card_record(
    card: CardRecord,
    *,
    image_paths: dict[str, str] | None = None,
    preferred_versions: tuple[str, ...] = ("normal", "art_crop"),
) -> dict[str, Any]:
    """Serialize one local card record into the MCP response schema."""

    image_paths = image_paths or {}
    return {
        "scryfall_id": card.scryfall_id,
        "oracle_id": card.oracle_id,
        "name": card.name,
        "set_code": card.set_code,
        "released_at": card.released_at,
        "type_line": card.type_line,
        "oracle_text": card.oracle_text,
        "mana_cost": card.mana_cost,
        "rarity": card.rarity,
        "collector_number": card.collector_number,
        "image_paths": {
            "normal": image_paths.get("normal"),
            "art_crop": image_paths.get("art_crop"),
        },
        "preferred_image_path": _preferred_image_path(
            image_paths,
            preferred_versions=preferred_versions,
        ),
    }


def _serialize_matches(
    matches: list[CardMatch],
    *,
    store: SQLiteStore,
    preferred_versions: tuple[str, ...],
) -> list[dict[str, Any]]:
    """Serialize scored retrieval matches with batched image-path lookups."""

    card_ids = [match.card.scryfall_id for match in matches]
    image_map = _fetch_image_paths_by_variant(store, card_ids)
    serialized: list[dict[str, Any]] = []
    for match in matches:
        payload = _serialize_card_record(
            match.card,
            image_paths=image_map.get(match.card.scryfall_id, {}),
            preferred_versions=preferred_versions,
        )
        payload.update(
            {
                "score": match.score,
                "mode": match.mode,
                "explanation": match.explanation,
            }
        )
        serialized.append(payload)
    return serialized


def _search_response(
    *,
    results: list[dict[str, Any]],
    query_info: dict[str, Any],
    universe_info: dict[str, Any],
    presentation_guidance: dict[str, Any] | None = None,
    message: str | None = None,
    status: str | None = None,
) -> dict[str, Any]:
    """Build one MCP search response using the common contract."""

    resolved_status = status or ("ready" if results else "empty")
    return {
        "results": results,
        "query_info": query_info,
        "universe_info": universe_info,
        "presentation_guidance": presentation_guidance,
        "status": resolved_status,
        "message": message,
    }


def _blocked_search_response(
    *,
    query_info: dict[str, Any],
    universe_info: dict[str, Any],
    presentation_guidance: dict[str, Any] | None = None,
    message: str,
) -> dict[str, Any]:
    """Return a search response with blocked status and no results."""

    return _search_response(
        results=[],
        query_info=query_info,
        universe_info=universe_info,
        presentation_guidance=presentation_guidance,
        status="blocked",
        message=message,
    )


def _default_presentation_guidance(*, mode: str) -> dict[str, Any]:
    """Return one portable default presentation contract for one MCP response mode."""

    if mode in {"art_concept", "similar_art_from_card", "similar_art_from_path"}:
        return {
            "answer_mode": "image_first",
            "should_render_images": True,
            "preferred_image_variant": "art_crop",
            "show_provenance_by_default": True,
            "recommended_subset": "top_ranked_images",
            "subset_rule": None,
            "avoid_fallback_to_other_tools": True,
            "transparency_note": (
                "These results are ranked from the local cached image corpus and local image index."
            ),
            "demo_notes": [
                "Do not silently fall back to text search for art-only requests.",
            ],
        }
    if mode == "status_summary":
        return {
            "answer_mode": "status_summary",
            "should_render_images": False,
            "preferred_image_variant": None,
            "show_provenance_by_default": False,
            "recommended_subset": None,
            "subset_rule": None,
            "avoid_fallback_to_other_tools": False,
            "transparency_note": "Summarize readiness before running retrieval tools when state is uncertain.",
            "demo_notes": [
                "Use this payload to decide whether semantic text search or art search is ready.",
            ],
        }
    return {
        "answer_mode": "text_list",
        "should_render_images": False,
        "preferred_image_variant": "normal",
        "show_provenance_by_default": True,
        "recommended_subset": None,
        "subset_rule": None,
        "avoid_fallback_to_other_tools": False,
        "transparency_note": "Results come from local ScrAIFall retrieval over the synced local corpus.",
        "demo_notes": [
            "If images are rendered for card or text results, prefer full card images with variant='normal'.",
        ],
    }


def _presentation_guidance_for_search_cards(query_info: dict[str, Any]) -> dict[str, Any] | None:
    """Return optional presentation guidance for demo-oriented search-card answers."""

    guidance = _default_presentation_guidance(mode=str(query_info.get("mode") or "text"))
    detected_concepts = set(query_info.get("detected_concepts") or [])
    if "mana_creature" not in detected_concepts:
        return guidance
    guidance.update({
        "recommended_subset": "creature_only",
        "subset_rule": {
            "field": "type_line",
            "contains": "Creature",
        },
        "reason": (
            "The MTG term 'mana dork' conventionally refers to creatures, but the current "
            "semantic retrieval may also return other mana sources."
        ),
        "transparency_note": (
            "Presented creature-only results for demo clarity after the raw ScrAIFall retrieval call."
        ),
        "demo_notes": [
            "The MTG term 'mana dork' conventionally refers to creatures, but current semantic retrieval may also return other mana sources.",
        ],
    })
    return guidance


def _text_index_readiness(settings: Settings) -> dict[str, Any]:
    """Return whether semantic text search can run against the local index."""

    if not settings.database_path.exists():
        return _database_blocked_payload(settings)

    store = _open_store(settings)
    latest_sync = store.get_latest_completed_sync(settings.default_bulk_type)
    state = read_text_index_state(settings=settings)
    if state is None:
        return {
            "status": "blocked",
            "message": (
                "Semantic search is not ready because the text index state file is missing. "
                "Run `uv run scraifall setup web --semantic` or "
                "`uv run scraifall index text --ensure`."
            ),
        }

    reason: str | None = None
    if state.get("status") != "fresh":
        reason = state.get("reason") or f"text index state is {state.get('status')}"
    elif latest_sync is not None and state.get("source_run_id") != int(latest_sync["id"]):
        reason = "text index was built from an older sync run"
    elif latest_sync is not None and state.get("bulk_updated_at") != latest_sync["updated_at"]:
        reason = "text index bulk timestamp does not match the latest sync"

    if reason is not None:
        return {
            "status": "blocked",
            "message": (
                f"Semantic search is not ready ({reason}). Run `uv run scraifall setup web --semantic` "
                "or `uv run scraifall index text --rebuild`."
            ),
        }

    return {"status": "ready", "message": None}


def _resolve_image_universe(
    set_codes: str | list[str] | tuple[str, ...] | None,
    *,
    settings: Settings,
) -> tuple[list[str], dict[str, Any]]:
    """Resolve explicit or saved default image-universe set codes."""

    explicit_set_codes = _coerce_set_codes(set_codes)
    if explicit_set_codes:
        return explicit_set_codes, {
            "source": "explicit",
            "set_codes": explicit_set_codes,
            "effective_set_codes": explicit_set_codes,
            "scope_label": _format_set_scope(explicit_set_codes),
            "uses_saved_default": False,
            "saved_default_set_codes": list(settings.default_image_sets),
        }
    default_set_codes = list(settings.default_image_sets)
    if default_set_codes:
        return default_set_codes, {
            "source": "saved_default",
            "set_codes": default_set_codes,
            "effective_set_codes": default_set_codes,
            "scope_label": _format_set_scope(default_set_codes),
            "uses_saved_default": True,
            "saved_default_set_codes": default_set_codes,
        }
    return [], {
        "source": "none",
        "set_codes": [],
        "effective_set_codes": [],
        "scope_label": "not configured",
        "uses_saved_default": False,
        "saved_default_set_codes": [],
    }


def _resolve_card_search_universe(
    set_codes: str | list[str] | tuple[str, ...] | None,
    *,
    all_sets: bool,
    settings: Settings,
) -> tuple[list[str], dict[str, Any]]:
    """Resolve the default card-search scope for MCP queries."""

    explicit_set_codes = _coerce_set_codes(set_codes)
    if explicit_set_codes:
        return explicit_set_codes, {
            "source": "explicit",
            "set_codes": explicit_set_codes,
            "effective_set_codes": explicit_set_codes,
            "scope_label": _format_set_scope(explicit_set_codes),
            "uses_saved_default": False,
            "saved_default_set_codes": list(settings.default_image_sets),
            "all_sets": False,
        }
    if all_sets:
        return [], {
            "source": "all_cards",
            "set_codes": [],
            "effective_set_codes": [],
            "scope_label": "all cards",
            "uses_saved_default": False,
            "saved_default_set_codes": list(settings.default_image_sets),
            "all_sets": True,
        }
    default_set_codes = list(settings.default_image_sets)
    if default_set_codes:
        return default_set_codes, {
            "source": "saved_default",
            "set_codes": default_set_codes,
            "effective_set_codes": default_set_codes,
            "scope_label": _format_set_scope(default_set_codes),
            "uses_saved_default": True,
            "saved_default_set_codes": default_set_codes,
            "all_sets": False,
        }
    return [], {
        "source": "all_cards",
        "set_codes": [],
        "effective_set_codes": [],
        "scope_label": "all cards",
        "uses_saved_default": False,
        "saved_default_set_codes": [],
        "all_sets": True,
    }


def _database_missing_status_payload(settings: Settings) -> dict[str, Any]:
    """Return a non-mutating status payload when SQLite is absent."""

    universe_set_codes, universe_info = _resolve_image_universe(None, settings=settings)
    text_runtime = get_embedding_runtime_status()
    image_runtime = get_image_embedding_runtime_status(settings=settings)
    return {
        "status": "blocked",
        "message": "The local SQLite corpus is missing. Run `uv run scraifall sync` first.",
        "database": {
            "path": str(settings.database_path),
            "exists": False,
            "total_cards": 0,
        },
        "latest_sync": None,
        "image_universe": universe_info,
        "text_index": {
            "status": "missing",
            "reason": "local SQLite corpus is missing",
            "collection_name": settings.text_collection_name,
            "provider": text_runtime["provider"],
            "indexed_count": 0,
            "updated_at": None,
        },
        "text_embedding_runtime": text_runtime,
        "image_corpus": {
            "set_scope": universe_set_codes,
            "total_cards": 0,
            "cached_cards_by_version": {"normal": 0, "art_crop": 0},
            "latest_run": None,
        },
        "image_index": {
            "status": "missing",
            "reason": "local SQLite corpus is missing",
            "collection_name": settings.art_collection_name,
            "provider": image_runtime["provider"],
            "model_name": image_runtime["model_name"],
            "image_version": "art_crop",
            "indexed_count": 0,
            "cached_source_images": 0,
            "updated_at": None,
            "set_scope": universe_set_codes,
        },
        "image_embedding_runtime": image_runtime,
        "demo_readiness": {
            "literal_text_search": {"ready": False, "reason": "local SQLite corpus is missing"},
            "semantic_text_search": {"ready": False, "reason": "text index cannot exist before sync"},
            "art_concept_search": {"ready": False, "reason": "image corpus and image index are unavailable"},
            "image_to_image_search": {"ready": False, "reason": "image corpus and image index are unavailable"},
        },
    }


def get_system_status_tool(
    *,
    set_codes: str | list[str] | tuple[str, ...] | None = None,
    image_version: str = "art_crop",
    settings: Settings | None = None,
) -> dict[str, Any]:
    """Return a compact read-only view of local demo readiness."""

    settings = settings or get_settings()
    if not settings.database_path.exists():
        payload = _database_missing_status_payload(settings)
        payload["presentation_guidance"] = _default_presentation_guidance(mode="status_summary")
        return payload

    store = SQLiteStore(settings.database_path)
    effective_set_codes, universe_info = _resolve_image_universe(set_codes, settings=settings)
    latest_sync = store.get_latest_completed_sync(settings.default_bulk_type)
    text_index = _cli_text_index_status_payload(store)
    image_corpus = _cli_image_cache_status_payload(store, set_codes=effective_set_codes)
    image_index = _cli_image_index_status_payload(
        store,
        image_version=image_version,
        set_codes=effective_set_codes,
    )
    text_ready = text_index.get("status") == "fresh" and not text_index.get("reason")
    image_universe_ready = bool(effective_set_codes)
    image_corpus_ready = int(image_corpus["cached_cards_by_version"].get(image_version, 0) or 0) > 0
    image_index_ready = image_index.get("status") == "fresh" and not image_index.get("reason")
    demo_readiness = {
        "literal_text_search": {"ready": True, "reason": None},
        "semantic_text_search": {
            "ready": text_ready,
            "reason": None if text_ready else (text_index.get("reason") or "text index is not ready"),
        },
        "art_concept_search": {
            "ready": image_universe_ready and image_corpus_ready and image_index_ready,
            "reason": None
            if image_universe_ready and image_corpus_ready and image_index_ready
            else (
                "saved default image universe is not configured"
                if not image_universe_ready
                else image_index.get("reason")
                or "cached art corpus is missing for the active image universe"
            ),
        },
        "image_to_image_search": {
            "ready": image_universe_ready and image_corpus_ready and image_index_ready,
            "reason": None
            if image_universe_ready and image_corpus_ready and image_index_ready
            else (
                "saved default image universe is not configured"
                if not image_universe_ready
                else image_index.get("reason")
                or "cached art corpus is missing for the active image universe"
            ),
        },
    }
    overall_status = "ready"
    if not all(item["ready"] for item in demo_readiness.values()):
        overall_status = "partial"

    return {
        "status": overall_status,
        "message": (
            "Local ScrAIFall demo status is ready."
            if overall_status == "ready"
            else "Local ScrAIFall demo status is partially ready; check the readiness fields below."
        ),
        "database": {
            "path": str(settings.database_path),
            "exists": True,
            "total_cards": store.get_total_card_count(),
        },
        "latest_sync": None
        if latest_sync is None
        else {
            "id": int(latest_sync["id"]),
            "bulk_type": latest_sync["bulk_type"],
            "updated_at": latest_sync["updated_at"],
            "ended_at": latest_sync["ended_at"],
            "row_count": int(latest_sync["row_count"] or 0),
            "status": latest_sync["status"],
        },
        "image_universe": universe_info,
        "text_index": text_index,
        "text_embedding_runtime": get_embedding_runtime_status(),
        "image_corpus": image_corpus,
        "image_index": image_index,
        "image_embedding_runtime": get_image_embedding_runtime_status(settings=settings),
        "demo_readiness": demo_readiness,
        "presentation_guidance": _default_presentation_guidance(mode="status_summary"),
    }


def _image_index_readiness(
    *,
    set_codes: list[str],
    settings: Settings,
    image_version: str = "art_crop",
) -> dict[str, Any]:
    """Return whether one scoped image-search universe is ready."""

    if not settings.database_path.exists():
        return _database_blocked_payload(settings)

    if not set_codes:
        return {
            "status": "blocked",
            "message": (
                "Art search needs an explicit image universe. Save one with "
                "`uv run scraifall config image-scope --sets LEA,DOM` or pass `set_codes`."
            ),
        }

    store = _open_store(settings)
    source_stats = store.fetch_image_embedding_source_stats(
        image_version=image_version,
        set_codes=set_codes,
    )
    if int(source_stats.get("cached_count") or 0) == 0:
        set_scope = ",".join(code.upper() for code in set_codes)
        return {
            "status": "blocked",
            "message": (
                "No cached local art images were found for the active image universe. Run "
                f"`uv run scraifall setup image-search --sets {set_scope}` first."
            ),
        }

    latest_run = _resolve_covering_image_index_run(
        store,
        model_name=settings.local_image_embedding_model,
        image_version=image_version,
        set_codes=set_codes,
        source_stats=source_stats,
    )
    if latest_run is None:
        set_scope = ",".join(code.upper() for code in set_codes)
        exact_run = store.get_latest_completed_image_index_run(
            model_name=settings.local_image_embedding_model,
            image_version=image_version,
            set_scope=set_codes,
        )
        if exact_run is not None:
            failed_count = int(exact_run["failed_count"] or 0)
            indexed_count = int(exact_run["indexed_count"] or 0)
            cached_count = int(source_stats.get("cached_count") or 0)
            if failed_count > 0 and indexed_count + failed_count == cached_count:
                detail = exact_run["message"] or f"{failed_count} cached file(s) failed during embedding."
                return {
                    "status": "blocked",
                    "message": (
                        f"The local image index is incomplete for the active image universe: {detail} "
                        "Repair or remove the unreadable cached file, then rerun `uv run scraifall index images --ensure`."
                    ),
                }
        return {
            "status": "blocked",
            "message": (
                "The local image index is missing or stale for the active image universe. "
                f"Run `uv run scraifall setup image-search --sets {set_scope}`."
            ),
        }

    return {
        "status": "ready",
        "message": None,
        "model_name": settings.local_image_embedding_model,
        "image_version": image_version,
        "indexed_count": int(latest_run["indexed_count"] or 0),
        "updated_at": latest_run["ended_at"],
        "set_scope": set_codes,
    }


def search_cards_tool(
    *,
    name: str | None = None,
    oracle: str | None = None,
    semantic: str | None = None,
    colors: str | list[str] | tuple[str, ...] | None = None,
    color_identity: str | list[str] | tuple[str, ...] | None = None,
    mana_value: int | float | None = None,
    mana_value_min: int | float | None = None,
    mana_value_max: int | float | None = None,
    set_codes: str | list[str] | tuple[str, ...] | None = None,
    all_sets: bool = False,
    top_k: int = 10,
    semantic_min_score: float | None = None,
    normalize_mtg_lingo: bool = False,
    has_image_only: bool = False,
    settings: Settings | None = None,
) -> dict[str, Any]:
    """Search cards by one query mode plus small MTG filters such as set, colors, and mana value."""

    settings = settings or get_settings()
    effective_set_codes, universe_info = _resolve_card_search_universe(
        set_codes,
        all_sets=bool(all_sets),
        settings=settings,
    )
    normalized_colors = _coerce_color_filter(colors, field_name="colors")
    normalized_color_identity = _coerce_color_filter(
        color_identity,
        field_name="color_identity",
    )
    _validate_mana_value_filters(
        mana_value=mana_value,
        mana_value_min=mana_value_min,
        mana_value_max=mana_value_max,
    )
    if not settings.database_path.exists():
        blocked = _database_blocked_payload(settings)
        return _blocked_search_response(
            query_info=_with_provenance(
                {"mode": None},
                mcp_tool_name="search_cards",
                mcp_tool_call=_render_call(
                    "search_cards",
                    name=name,
                    oracle=oracle,
                    semantic=semantic,
                    colors=normalized_colors,
                    color_identity=normalized_color_identity,
                    mana_value=mana_value,
                    mana_value_min=mana_value_min,
                    mana_value_max=mana_value_max,
                    set_codes=effective_set_codes,
                    all_sets=bool(all_sets),
                    top_k=_coerce_top_k(top_k, default=10),
                    semantic_min_score=semantic_min_score,
                    normalize_mtg_lingo=bool(normalize_mtg_lingo),
                    has_image_only=bool(has_image_only),
                ),
                backend_python_call=_render_call(
                    "find_cards",
                    name=name,
                    oracle=oracle,
                    semantic=semantic,
                    colors=normalized_colors or None,
                    color_identity=normalized_color_identity or None,
                    mv=mana_value,
                    mv_min=mana_value_min,
                    mv_max=mana_value_max,
                    set_codes=effective_set_codes or None,
                    top_k=_coerce_top_k(top_k, default=10),
                    min_score=semantic_min_score,
                    has_image=True if has_image_only else None,
                    normalize_mtg_lingo=bool(normalize_mtg_lingo),
                ),
                retrieval_basis="local ScrAIFall retrieval is blocked because SQLite is missing",
                effective_set_codes=effective_set_codes,
                effective_colors=normalized_colors,
                effective_color_identity=normalized_color_identity,
                effective_mana_value=mana_value,
                effective_mana_value_min=mana_value_min,
                effective_mana_value_max=mana_value_max,
            ),
            universe_info={
                **universe_info,
            },
            message=blocked["message"],
        )

    active_query_modes = [
        label
        for label, value in (("name", name), ("oracle", oracle), ("semantic", semantic))
        if value and str(value).strip()
    ]
    query_info: dict[str, Any] = {
        "mode": active_query_modes[0] if len(active_query_modes) == 1 else None,
        "name": name,
        "oracle": oracle,
        "semantic": semantic,
        "colors": normalized_colors,
        "color_identity": normalized_color_identity,
        "mana_value": mana_value,
        "mana_value_min": mana_value_min,
        "mana_value_max": mana_value_max,
        "all_sets": bool(all_sets),
        "top_k": _coerce_top_k(top_k, default=10),
        "semantic_min_score": semantic_min_score,
        "normalize_mtg_lingo": bool(normalize_mtg_lingo),
    }
    if len(active_query_modes) != 1:
        query_info = _with_provenance(
            query_info,
            mcp_tool_name="search_cards",
            mcp_tool_call=_render_call(
                "search_cards",
                name=name,
                oracle=oracle,
                semantic=semantic,
                colors=normalized_colors,
                color_identity=normalized_color_identity,
                mana_value=mana_value,
                mana_value_min=mana_value_min,
                mana_value_max=mana_value_max,
                set_codes=effective_set_codes,
                all_sets=bool(all_sets),
                top_k=query_info["top_k"],
                semantic_min_score=semantic_min_score,
                normalize_mtg_lingo=bool(normalize_mtg_lingo),
                has_image_only=bool(has_image_only),
            ),
            backend_python_call=_render_call(
                "find_cards",
                name=name,
                oracle=oracle,
                semantic=semantic,
                colors=normalized_colors or None,
                color_identity=normalized_color_identity or None,
                mv=mana_value,
                mv_min=mana_value_min,
                mv_max=mana_value_max,
                set_codes=effective_set_codes or None,
                top_k=query_info["top_k"],
                min_score=semantic_min_score,
                has_image=True if has_image_only else None,
                normalize_mtg_lingo=bool(normalize_mtg_lingo),
            ),
            retrieval_basis="ambiguous primary query mode prevented retrieval",
            effective_set_codes=effective_set_codes,
            effective_colors=normalized_colors,
            effective_color_identity=normalized_color_identity,
            effective_mana_value=mana_value,
            effective_mana_value_min=mana_value_min,
            effective_mana_value_max=mana_value_max,
        )
        return _blocked_search_response(
            query_info=query_info,
            universe_info=universe_info,
            message="Provide exactly one primary query mode: name, oracle, or semantic.",
        )

    if active_query_modes[0] == "semantic":
        readiness = _text_index_readiness(settings)
        if readiness["status"] != "ready":
            query_info = _with_provenance(
                query_info,
                mcp_tool_name="search_cards",
                mcp_tool_call=_render_call(
                    "search_cards",
                    name=name,
                    oracle=oracle,
                    semantic=semantic,
                    colors=normalized_colors,
                    color_identity=normalized_color_identity,
                    mana_value=mana_value,
                    mana_value_min=mana_value_min,
                    mana_value_max=mana_value_max,
                    set_codes=effective_set_codes,
                    all_sets=bool(all_sets),
                    top_k=query_info["top_k"],
                    semantic_min_score=semantic_min_score,
                    normalize_mtg_lingo=bool(normalize_mtg_lingo),
                    has_image_only=bool(has_image_only),
                ),
                backend_python_call=_render_call(
                    "find_cards",
                    name=name,
                    oracle=oracle,
                    semantic=semantic,
                    colors=normalized_colors or None,
                    color_identity=normalized_color_identity or None,
                    mv=mana_value,
                    mv_min=mana_value_min,
                    mv_max=mana_value_max,
                    set_codes=effective_set_codes or None,
                    top_k=query_info["top_k"],
                    min_score=semantic_min_score,
                    has_image=True if has_image_only else None,
                    normalize_mtg_lingo=bool(normalize_mtg_lingo),
                ),
                retrieval_basis=_text_retrieval_basis("semantic"),
                original_query=semantic,
                effective_query=semantic,
                effective_set_codes=effective_set_codes,
                effective_colors=normalized_colors,
                effective_color_identity=normalized_color_identity,
                effective_mana_value=mana_value,
                effective_mana_value_min=mana_value_min,
                effective_mana_value_max=mana_value_max,
            )
            if normalize_mtg_lingo:
                normalized = normalize_mtg_query(semantic or "")
                query_info["normalized_query"] = normalized.normalized_query
                query_info["semantic_query"] = normalized.semantic_query
                query_info["detected_concepts"] = normalized.detected_concepts
                query_info["debug_notes"] = normalized.debug_notes
            return _blocked_search_response(
                query_info=query_info,
                universe_info=universe_info,
                presentation_guidance=_presentation_guidance_for_search_cards(query_info),
                message=readiness["message"],
            )
        if normalize_mtg_lingo:
            normalized = normalize_mtg_query(semantic or "")
            query_info["normalized_query"] = normalized.normalized_query
            query_info["semantic_query"] = normalized.semantic_query
            query_info["detected_concepts"] = normalized.detected_concepts
            query_info["debug_notes"] = normalized.debug_notes
        else:
            query_info["semantic_query"] = semantic

    primary_mode = active_query_modes[0]
    primary_query = {
        "name": name,
        "oracle": oracle,
        "semantic": semantic,
    }[primary_mode]
    query_info = _with_provenance(
        query_info,
        mcp_tool_name="search_cards",
        mcp_tool_call=_render_call(
            "search_cards",
            name=name,
            oracle=oracle,
            semantic=semantic,
            colors=normalized_colors,
            color_identity=normalized_color_identity,
            mana_value=mana_value,
            mana_value_min=mana_value_min,
            mana_value_max=mana_value_max,
            set_codes=effective_set_codes,
            all_sets=bool(all_sets),
            top_k=query_info["top_k"],
            semantic_min_score=semantic_min_score,
            normalize_mtg_lingo=bool(normalize_mtg_lingo),
            has_image_only=bool(has_image_only),
        ),
        backend_python_call=_render_call(
            "find_cards",
            name=name.strip() if isinstance(name, str) and name.strip() else None,
            oracle=oracle.strip() if isinstance(oracle, str) and oracle.strip() else None,
            semantic=semantic.strip() if isinstance(semantic, str) and semantic.strip() else None,
            colors=normalized_colors or None,
            color_identity=normalized_color_identity or None,
            mv=mana_value,
            mv_min=mana_value_min,
            mv_max=mana_value_max,
            set_codes=effective_set_codes or None,
            top_k=query_info["top_k"],
            min_score=semantic_min_score,
            has_image=True if has_image_only else None,
            normalize_mtg_lingo=bool(normalize_mtg_lingo),
        ),
        retrieval_basis=_text_retrieval_basis(primary_mode),
        original_query=primary_query,
        normalized_query=query_info.get("normalized_query"),
        effective_query=query_info.get("semantic_query") or primary_query,
        effective_set_codes=effective_set_codes,
        effective_colors=normalized_colors,
        effective_color_identity=normalized_color_identity,
        effective_mana_value=mana_value,
        effective_mana_value_min=mana_value_min,
        effective_mana_value_max=mana_value_max,
    )
    presentation_guidance = _presentation_guidance_for_search_cards(query_info)

    store = _open_store(settings)
    matches = find_cards_impl(
        name=name.strip() if isinstance(name, str) and name.strip() else None,
        oracle=oracle.strip() if isinstance(oracle, str) and oracle.strip() else None,
        semantic=semantic.strip() if isinstance(semantic, str) and semantic.strip() else None,
        colors=normalized_colors or None,
        color_identity=normalized_color_identity or None,
        mv=mana_value,
        mv_min=mana_value_min,
        mv_max=mana_value_max,
        set_codes=effective_set_codes or None,
        top_k=query_info["top_k"],
        min_score=semantic_min_score,
        has_image=True if has_image_only else None,
        normalize_mtg_lingo=normalize_mtg_lingo,
        settings=settings,
    )
    results = _serialize_matches(matches, store=store, preferred_versions=("normal", "art_crop"))
    message = None if results else "No matching cards were found in the local corpus."
    return _search_response(
        results=results,
        query_info=query_info,
        universe_info=universe_info,
        presentation_guidance=presentation_guidance,
        message=message,
    )


def get_card_tool(
    *,
    scryfall_id: str,
    settings: Settings | None = None,
) -> dict[str, Any]:
    """Fetch one card by Scryfall ID with cached-image availability."""

    settings = settings or get_settings()
    if not settings.database_path.exists():
        blocked = _database_blocked_payload(settings)
        return {
            "card": None,
            "status": blocked["status"],
            "message": blocked["message"],
        }

    store = _open_store(settings)
    card = store.fetch_card_by_id(scryfall_id)
    if card is None:
        return {
            "card": None,
            "status": "empty",
            "message": f"No card with scryfall_id={scryfall_id!r} was found.",
        }
    image_map = _fetch_image_paths_by_variant(store, [card.scryfall_id])
    return {
        "card": _serialize_card_record(
            card,
            image_paths=image_map.get(card.scryfall_id, {}),
            preferred_versions=("normal", "art_crop"),
        ),
        "status": "ready",
        "message": None,
    }


def search_art_tool(
    *,
    query: str,
    set_codes: str | list[str] | tuple[str, ...] | None = None,
    colors: str | list[str] | tuple[str, ...] | None = None,
    color_identity: str | list[str] | tuple[str, ...] | None = None,
    mana_value: int | float | None = None,
    mana_value_min: int | float | None = None,
    mana_value_max: int | float | None = None,
    top_k: int = 20,
    image_min_score: float | None = None,
    settings: Settings | None = None,
) -> dict[str, Any]:
    """Search cached local art crops with a text prompt."""

    settings = settings or get_settings()
    effective_set_codes, universe_info = _resolve_image_universe(set_codes, settings=settings)
    normalized_colors = _coerce_color_filter(colors, field_name="colors")
    normalized_color_identity = _coerce_color_filter(
        color_identity,
        field_name="color_identity",
    )
    _validate_mana_value_filters(
        mana_value=mana_value,
        mana_value_min=mana_value_min,
        mana_value_max=mana_value_max,
    )
    query_info = {
        "mode": "art_concept",
        "query": query,
        "colors": normalized_colors,
        "color_identity": normalized_color_identity,
        "mana_value": mana_value,
        "mana_value_min": mana_value_min,
        "mana_value_max": mana_value_max,
        "top_k": _coerce_top_k(top_k, default=20),
        "image_min_score": image_min_score,
    }
    query_info = _with_provenance(
        query_info,
        mcp_tool_name="search_art",
        mcp_tool_call=_render_call(
            "search_art",
            query=query,
            colors=normalized_colors,
            color_identity=normalized_color_identity,
            mana_value=mana_value,
            mana_value_min=mana_value_min,
            mana_value_max=mana_value_max,
            set_codes=effective_set_codes,
            top_k=query_info["top_k"],
            image_min_score=image_min_score,
        ),
        backend_python_call=_render_call(
            "find_cards_by_image_query",
            query=query,
            colors=normalized_colors or None,
            color_identity=normalized_color_identity or None,
            mana_value=mana_value,
            mana_value_min=mana_value_min,
            mana_value_max=mana_value_max,
            set_codes=effective_set_codes,
            top_k=query_info["top_k"],
            min_score=image_min_score,
        ),
        retrieval_basis=_image_retrieval_basis("art_concept"),
        original_query=query,
        effective_query=query,
        effective_set_codes=effective_set_codes,
        effective_colors=normalized_colors,
        effective_color_identity=normalized_color_identity,
        effective_mana_value=mana_value,
        effective_mana_value_min=mana_value_min,
        effective_mana_value_max=mana_value_max,
    )
    presentation_guidance = _default_presentation_guidance(mode=str(query_info.get("mode") or "art_concept"))
    if not query.strip():
        return _blocked_search_response(
            query_info=query_info,
            universe_info=universe_info,
            presentation_guidance=presentation_guidance,
            message="Provide a non-empty art query.",
        )

    readiness = _image_index_readiness(
        set_codes=effective_set_codes,
        settings=settings,
        image_version="art_crop",
    )
    if readiness["status"] != "ready":
        return _blocked_search_response(
            query_info=query_info,
            universe_info=universe_info,
            presentation_guidance=presentation_guidance,
            message=readiness["message"],
        )

    store = _open_store(settings)
    matches = find_cards_by_image_query_impl(
        query=query,
        colors=normalized_colors or None,
        color_identity=normalized_color_identity or None,
        mana_value=mana_value,
        mana_value_min=mana_value_min,
        mana_value_max=mana_value_max,
        set_codes=effective_set_codes,
        top_k=query_info["top_k"],
        min_score=image_min_score,
        settings=settings,
    )
    results = _serialize_matches(matches, store=store, preferred_versions=("art_crop", "normal"))
    message = (
        None if results else "No matching card art was found in the active local image universe."
    )
    return _search_response(
        results=results,
        query_info=query_info,
        universe_info=universe_info,
        presentation_guidance=presentation_guidance,
        message=message,
    )


def find_similar_art_from_card_tool(
    *,
    card_id: str,
    set_codes: str | list[str] | tuple[str, ...] | None = None,
    colors: str | list[str] | tuple[str, ...] | None = None,
    color_identity: str | list[str] | tuple[str, ...] | None = None,
    mana_value: int | float | None = None,
    mana_value_min: int | float | None = None,
    mana_value_max: int | float | None = None,
    top_k: int = 20,
    image_min_score: float | None = None,
    settings: Settings | None = None,
) -> dict[str, Any]:
    """Find visually similar cached card art from one cached card reference."""

    settings = settings or get_settings()
    effective_set_codes, universe_info = _resolve_image_universe(set_codes, settings=settings)
    normalized_colors = _coerce_color_filter(colors, field_name="colors")
    normalized_color_identity = _coerce_color_filter(
        color_identity,
        field_name="color_identity",
    )
    _validate_mana_value_filters(
        mana_value=mana_value,
        mana_value_min=mana_value_min,
        mana_value_max=mana_value_max,
    )
    query_info = {
        "mode": "similar_art_from_card",
        "card_id": card_id,
        "colors": normalized_colors,
        "color_identity": normalized_color_identity,
        "mana_value": mana_value,
        "mana_value_min": mana_value_min,
        "mana_value_max": mana_value_max,
        "top_k": _coerce_top_k(top_k, default=20),
        "image_min_score": image_min_score,
    }
    query_info = _with_provenance(
        query_info,
        mcp_tool_name="find_similar_art_from_card",
        mcp_tool_call=_render_call(
            "find_similar_art_from_card",
            card_id=card_id,
            colors=normalized_colors,
            color_identity=normalized_color_identity,
            mana_value=mana_value,
            mana_value_min=mana_value_min,
            mana_value_max=mana_value_max,
            set_codes=effective_set_codes,
            top_k=query_info["top_k"],
            image_min_score=image_min_score,
        ),
        backend_python_call=_render_call(
            "find_similar_card_art",
            card_id=card_id,
            colors=normalized_colors or None,
            color_identity=normalized_color_identity or None,
            mana_value=mana_value,
            mana_value_min=mana_value_min,
            mana_value_max=mana_value_max,
            set_codes=effective_set_codes,
            top_k=query_info["top_k"],
            min_score=image_min_score,
        ),
        retrieval_basis=_image_retrieval_basis("similar_art_from_card"),
        effective_query=card_id,
        effective_set_codes=effective_set_codes,
        effective_colors=normalized_colors,
        effective_color_identity=normalized_color_identity,
        effective_mana_value=mana_value,
        effective_mana_value_min=mana_value_min,
        effective_mana_value_max=mana_value_max,
    )
    presentation_guidance = _default_presentation_guidance(mode=str(query_info.get("mode") or "similar_art_from_card"))
    readiness = _image_index_readiness(
        set_codes=effective_set_codes,
        settings=settings,
        image_version="art_crop",
    )
    if readiness["status"] != "ready":
        return _blocked_search_response(
            query_info=query_info,
            universe_info=universe_info,
            presentation_guidance=presentation_guidance,
            message=readiness["message"],
        )

    store = _open_store(settings)
    try:
        matches = find_similar_card_art_impl(
            card_id=card_id,
            colors=normalized_colors or None,
            color_identity=normalized_color_identity or None,
            mana_value=mana_value,
            mana_value_min=mana_value_min,
            mana_value_max=mana_value_max,
            set_codes=effective_set_codes,
            top_k=query_info["top_k"],
            min_score=image_min_score,
            settings=settings,
        )
    except (FileNotFoundError, ValueError) as exc:
        return _blocked_search_response(
            query_info=query_info,
            universe_info=universe_info,
            presentation_guidance=presentation_guidance,
            message=str(exc),
        )
    results = _serialize_matches(matches, store=store, preferred_versions=("art_crop", "normal"))
    message = (
        None
        if results
        else "No visually similar card art was found in the active local image universe."
    )
    return _search_response(
        results=results,
        query_info=query_info,
        universe_info=universe_info,
        presentation_guidance=presentation_guidance,
        message=message,
    )


def find_similar_art_from_path_tool(
    *,
    local_image_path: str,
    set_codes: str | list[str] | tuple[str, ...] | None = None,
    colors: str | list[str] | tuple[str, ...] | None = None,
    color_identity: str | list[str] | tuple[str, ...] | None = None,
    mana_value: int | float | None = None,
    mana_value_min: int | float | None = None,
    mana_value_max: int | float | None = None,
    top_k: int = 20,
    image_min_score: float | None = None,
    settings: Settings | None = None,
) -> dict[str, Any]:
    """Find visually similar cached card art from one local reference image path."""

    settings = settings or get_settings()
    effective_set_codes, universe_info = _resolve_image_universe(set_codes, settings=settings)
    normalized_colors = _coerce_color_filter(colors, field_name="colors")
    normalized_color_identity = _coerce_color_filter(
        color_identity,
        field_name="color_identity",
    )
    _validate_mana_value_filters(
        mana_value=mana_value,
        mana_value_min=mana_value_min,
        mana_value_max=mana_value_max,
    )
    query_info = {
        "mode": "similar_art_from_path",
        "local_image_path": str(local_image_path),
        "colors": normalized_colors,
        "color_identity": normalized_color_identity,
        "mana_value": mana_value,
        "mana_value_min": mana_value_min,
        "mana_value_max": mana_value_max,
        "top_k": _coerce_top_k(top_k, default=20),
        "image_min_score": image_min_score,
    }
    query_info = _with_provenance(
        query_info,
        mcp_tool_name="find_similar_art_from_path",
        mcp_tool_call=_render_call(
            "find_similar_art_from_path",
            local_image_path=str(local_image_path),
            colors=normalized_colors,
            color_identity=normalized_color_identity,
            mana_value=mana_value,
            mana_value_min=mana_value_min,
            mana_value_max=mana_value_max,
            set_codes=effective_set_codes,
            top_k=query_info["top_k"],
            image_min_score=image_min_score,
        ),
        backend_python_call=_render_call(
            "find_cards_by_similar_image",
            query_image_path=str(local_image_path),
            colors=normalized_colors or None,
            color_identity=normalized_color_identity or None,
            mana_value=mana_value,
            mana_value_min=mana_value_min,
            mana_value_max=mana_value_max,
            set_codes=effective_set_codes,
            top_k=query_info["top_k"],
            min_score=image_min_score,
        ),
        retrieval_basis=_image_retrieval_basis("similar_art_from_path"),
        original_query=str(local_image_path),
        effective_query=str(local_image_path),
        effective_set_codes=effective_set_codes,
        effective_colors=normalized_colors,
        effective_color_identity=normalized_color_identity,
        effective_mana_value=mana_value,
        effective_mana_value_min=mana_value_min,
        effective_mana_value_max=mana_value_max,
    )
    presentation_guidance = _default_presentation_guidance(mode=str(query_info.get("mode") or "similar_art_from_path"))
    readiness = _image_index_readiness(
        set_codes=effective_set_codes,
        settings=settings,
        image_version="art_crop",
    )
    if readiness["status"] != "ready":
        return _blocked_search_response(
            query_info=query_info,
            universe_info=universe_info,
            presentation_guidance=presentation_guidance,
            message=readiness["message"],
        )

    store = _open_store(settings)
    try:
        matches = find_cards_by_similar_image_impl(
            query_image_path=local_image_path,
            colors=normalized_colors or None,
            color_identity=normalized_color_identity or None,
            mana_value=mana_value,
            mana_value_min=mana_value_min,
            mana_value_max=mana_value_max,
            set_codes=effective_set_codes,
            top_k=query_info["top_k"],
            min_score=image_min_score,
            settings=settings,
        )
    except (FileNotFoundError, ValueError) as exc:
        return _blocked_search_response(
            query_info=query_info,
            universe_info=universe_info,
            presentation_guidance=presentation_guidance,
            message=str(exc),
        )
    results = _serialize_matches(matches, store=store, preferred_versions=("art_crop", "normal"))
    message = (
        None
        if results
        else "No visually similar card art was found in the active local image universe."
    )
    return _search_response(
        results=results,
        query_info=query_info,
        universe_info=universe_info,
        presentation_guidance=presentation_guidance,
        message=message,
    )


def get_card_image_tool(
    *,
    card_id: str,
    variant: str | None = None,
    settings: Settings | None = None,
) -> dict[str, Any]:
    """Return absolute local cached image paths for one card when available."""

    settings = settings or get_settings()
    if not settings.database_path.exists():
        blocked = _database_blocked_payload(settings)
        return {
            "card_id": card_id,
            "variant": variant,
            "image_paths": {"normal": None, "art_crop": None},
            "preferred_image_path": None,
            "status": blocked["status"],
            "message": blocked["message"],
        }

    try:
        normalized_variant = _coerce_variant(variant)
    except ValueError as exc:
        return {
            "card_id": card_id,
            "variant": variant,
            "image_paths": {"normal": None, "art_crop": None},
            "preferred_image_path": None,
            "status": "blocked",
            "message": str(exc),
        }

    store = _open_store(settings)
    card = store.fetch_card_by_id(card_id)
    if card is None:
        return {
            "card_id": card_id,
            "variant": normalized_variant,
            "image_paths": {"normal": None, "art_crop": None},
            "preferred_image_path": None,
            "status": "empty",
            "message": f"No card with scryfall_id={card_id!r} was found.",
        }

    image_paths = _fetch_image_paths_by_variant(store, [card_id]).get(card_id, {})
    preferred_versions = (normalized_variant,) if normalized_variant else ("normal", "art_crop")
    preferred_image_path = _preferred_image_path(
        image_paths,
        preferred_versions=preferred_versions,
    )
    if preferred_image_path is None:
        target_label = normalized_variant or "normal/art_crop"
        return {
            "card_id": card_id,
            "variant": normalized_variant,
            "alt_text": f"{card.name} ({target_label})",
            "image_paths": {
                "normal": image_paths.get("normal"),
                "art_crop": image_paths.get("art_crop"),
            },
            "preferred_image_path": None,
            "status": "empty",
            "message": (f"No cached {target_label} image is available locally for {card.name}."),
        }

    return {
        "card_id": card_id,
        "variant": normalized_variant,
        "alt_text": f"{card.name} ({normalized_variant or 'preferred'})",
        "image_paths": {
            "normal": image_paths.get("normal"),
            "art_crop": image_paths.get("art_crop"),
        },
        "preferred_image_path": preferred_image_path,
        "status": "ready",
        "message": None,
    }


def _load_mcp_server_class():
    """Load the MCP server class from the installed SDK.

    The project targets the current MCP 2.x API, where ``FastMCP`` was renamed to
    ``MCPServer``. A compatibility fallback is kept for older 1.x environments so
    local development does not break if a contributor still has the older package.
    """

    try:
        from mcp.server import MCPServer

        return MCPServer
    except ImportError:
        try:
            from mcp.server.mcpserver import MCPServer

            return MCPServer
        except ImportError:
            try:
                from mcp.server.fastmcp import FastMCP

                return FastMCP
            except ImportError as exc:
                raise RuntimeError(
                    "The `mcp` package is installed, but no supported server entrypoint was found. "
                    "Install a current MCP SDK with `uv sync`, or use a compatible 1.x release."
                ) from exc


def create_mcp_server():
    """Create the local stdio MCP server when the SDK is installed."""

    mcp_server_class = _load_mcp_server_class()
    server = mcp_server_class(
        "ScrAIFall",
        description=(
            "Local read-only MCP server for Magic: The Gathering card lookup, "
            "Oracle/concept search, and cached card-art retrieval over the ScrAIFall dataset."
        ),
        instructions=(
            "This server only covers Magic: The Gathering cards and card art sourced through the "
            "local ScrAIFall data stack. Prefer these tools for MTG card lookup, Oracle-text search, "
            "semantic concept search, and cached local card-art retrieval. By default, include a "
            "compact provenance block in ScrAIFall answers with the exact MCP tool call, backend "
            "Python retrieval call, retrieval basis, and relevant scope or normalized-query details."
        ),
    )

    @server.tool()
    # pylint: disable=too-many-positional-arguments
    def search_cards(
        name: str | None = None,
        oracle: str | None = None,
        semantic: str | None = None,
        colors: list[str] | None = None,
        color_identity: list[str] | None = None,
        mana_value: int | float | None = None,
        mana_value_min: int | float | None = None,
        mana_value_max: int | float | None = None,
        set_codes: list[str] | None = None,
        all_sets: bool = False,
        top_k: int = 10,
        semantic_min_score: float | None = None,
        normalize_mtg_lingo: bool = False,
        has_image_only: bool = False,
    ) -> dict[str, Any]:
        """Search Magic: The Gathering cards by name, Oracle text, or semantic concept with small MTG filters."""

        return search_cards_tool(
            name=name,
            oracle=oracle,
            semantic=semantic,
            colors=colors,
            color_identity=color_identity,
            mana_value=mana_value,
            mana_value_min=mana_value_min,
            mana_value_max=mana_value_max,
            set_codes=set_codes,
            all_sets=all_sets,
            top_k=top_k,
            semantic_min_score=semantic_min_score,
            normalize_mtg_lingo=normalize_mtg_lingo,
            has_image_only=has_image_only,
        )

    @server.tool()
    def get_card(scryfall_id: str) -> dict[str, Any]:
        """Fetch one Magic: The Gathering card by Scryfall ID with cached-image availability."""

        return get_card_tool(scryfall_id=scryfall_id)

    @server.tool()
    def search_art(
        query: str,
        set_codes: list[str] | None = None,
        colors: list[str] | None = None,
        color_identity: list[str] | None = None,
        mana_value: int | float | None = None,
        mana_value_min: int | float | None = None,
        mana_value_max: int | float | None = None,
        top_k: int = 20,
        image_min_score: float | None = None,
    ) -> dict[str, Any]:
        """Search cached local Magic: The Gathering card art with a text prompt."""

        return search_art_tool(
            query=query,
            set_codes=set_codes,
            colors=colors,
            color_identity=color_identity,
            mana_value=mana_value,
            mana_value_min=mana_value_min,
            mana_value_max=mana_value_max,
            top_k=top_k,
            image_min_score=image_min_score,
        )

    @server.tool()
    def find_similar_art_from_card(
        card_id: str,
        set_codes: list[str] | None = None,
        colors: list[str] | None = None,
        color_identity: list[str] | None = None,
        mana_value: int | float | None = None,
        mana_value_min: int | float | None = None,
        mana_value_max: int | float | None = None,
        top_k: int = 20,
        image_min_score: float | None = None,
    ) -> dict[str, Any]:
        """Find visually similar cached Magic: The Gathering card art from one local card reference."""

        return find_similar_art_from_card_tool(
            card_id=card_id,
            set_codes=set_codes,
            colors=colors,
            color_identity=color_identity,
            mana_value=mana_value,
            mana_value_min=mana_value_min,
            mana_value_max=mana_value_max,
            top_k=top_k,
            image_min_score=image_min_score,
        )

    @server.tool()
    def find_similar_art_from_path(
        local_image_path: str,
        set_codes: list[str] | None = None,
        colors: list[str] | None = None,
        color_identity: list[str] | None = None,
        mana_value: int | float | None = None,
        mana_value_min: int | float | None = None,
        mana_value_max: int | float | None = None,
        top_k: int = 20,
        image_min_score: float | None = None,
    ) -> dict[str, Any]:
        """Find visually similar cached Magic: The Gathering card art from one local image path."""

        return find_similar_art_from_path_tool(
            local_image_path=local_image_path,
            set_codes=set_codes,
            colors=colors,
            color_identity=color_identity,
            mana_value=mana_value,
            mana_value_min=mana_value_min,
            mana_value_max=mana_value_max,
            top_k=top_k,
            image_min_score=image_min_score,
        )

    @server.tool()
    def get_card_image(card_id: str, variant: str | None = None) -> dict[str, Any]:
        """Return cached absolute local Magic: The Gathering card-image paths for one card."""

        return get_card_image_tool(card_id=card_id, variant=variant)

    @server.tool()
    def get_system_status(
        set_codes: list[str] | None = None,
        image_version: str = "art_crop",
    ) -> dict[str, Any]:
        """Return a compact read-only ScrAIFall readiness snapshot for local demos."""

        return get_system_status_tool(set_codes=set_codes, image_version=image_version)

    return server


def main() -> None:
    """Run the ScrAIFall MCP server over stdio for local Codex usage."""

    create_mcp_server().run(transport="stdio")
