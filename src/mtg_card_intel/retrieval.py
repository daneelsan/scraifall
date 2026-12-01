"""High-level card retrieval helpers for name, lexical, and semantic search."""

from __future__ import annotations

from collections import defaultdict
from difflib import get_close_matches
import json
from pathlib import Path
import re
from typing import Any

from .config import Settings, get_settings
from .embeddings import (
    EmbeddingProvider,
    build_text_index as build_text_index_impl,
    build_image_index as build_image_index_impl,
    image_query,
    image_query_by_embedding,
    ImageEmbeddingProvider,
    resolve_cached_image_path,
    resolve_image_provider,
    semantic_query,
)
from .index_state import read_text_index_state
from .lingo import get_mtg_lingo_entries, normalize_mtg_query
from .normalize import infer_gameplay_hints, normalize_text
from .storage import SQLiteStore
from .types import CardMatch, CardRecord, IndexReport, NormalizedQuery


def build_text_index(
    provider: str | EmbeddingProvider | None = "local",
    rebuild: bool = False,
    batch_size: int = 256,
    verbose: bool = True,
    settings: Settings | None = None,
) -> IndexReport:
    """Build the semantic text index using the configured local SQLite data."""

    settings = settings or get_settings()
    store = SQLiteStore(settings.database_path)
    store.initialize()
    return build_text_index_impl(
        store,
        provider=provider,
        rebuild=rebuild,
        batch_size=batch_size,
        verbose=verbose,
        settings=settings,
    )


def ensure_text_index(
    provider: str | EmbeddingProvider | None = "local",
    batch_size: int = 256,
    verbose: bool = True,
    settings: Settings | None = None,
) -> IndexReport:
    """Build the semantic text index only when the persisted state says it is needed."""

    settings = settings or get_settings()
    store = SQLiteStore(settings.database_path)
    store.initialize()

    state = read_text_index_state(settings)
    latest_sync = store.get_latest_completed_sync(settings.default_bulk_type)

    reason: str | None = None
    rebuild = False
    if state is None:
        reason = "text index state file is missing"
        rebuild = True
    elif state.get("status") != "fresh":
        reason = state.get("reason") or f"text index state is {state.get('status')}"
        rebuild = True
    elif latest_sync is None:
        rebuild = False
    elif state.get("source_run_id") != int(latest_sync["id"]):
        reason = "text index was built from an older sync run"
        rebuild = True
    elif state.get("bulk_updated_at") != latest_sync["updated_at"]:
        reason = "text index bulk timestamp does not match the latest sync"
        rebuild = True

    if rebuild:
        if verbose:
            print(f"[mtg-card-intel] Rebuilding text index because {reason}.")
        return build_text_index_impl(
            store,
            provider=provider,
            rebuild=True,
            batch_size=batch_size,
            verbose=verbose,
            settings=settings,
        )

    if verbose:
        print("[mtg-card-intel] Text index is already fresh; skipping rebuild.")
    provider_name = state.get("provider") or getattr(provider, "name", None) or str(provider or "local")
    return IndexReport(
        provider=provider_name,
        collection_name=settings.text_collection_name,
        indexed_count=int(state.get("indexed_count") or 0),
        rebuilt=False,
    )


def build_image_index(
    image_version: str = "art_crop",
    set_codes: list[str] | None = None,
    rebuild: bool = False,
    verbose: bool = True,
    settings: Settings | None = None,
    provider: str | ImageEmbeddingProvider | None = None,
) -> IndexReport:
    """Build the semantic art-image index using the configured local image corpus."""

    settings = settings or get_settings()
    store = SQLiteStore(settings.database_path)
    store.initialize()
    return build_image_index_impl(
        store,
        image_version=image_version,
        set_codes=set_codes,
        rebuild=rebuild,
        verbose=verbose,
        settings=settings,
        provider=provider,
    )


def ensure_image_index(
    image_version: str = "art_crop",
    set_codes: list[str] | None = None,
    verbose: bool = True,
    settings: Settings | None = None,
    provider: str | ImageEmbeddingProvider | None = None,
) -> IndexReport:
    """Build the art-image index only when the cached corpus changed."""

    settings = settings or get_settings()
    store = SQLiteStore(settings.database_path)
    store.initialize()

    image_provider = provider
    provider_name = getattr(provider, "model_name", None) or getattr(provider, "name", None)
    if provider_name is None:
        provider_name = settings.local_image_embedding_model

    source_stats = store.fetch_image_embedding_source_stats(
        image_version=image_version,
        set_codes=set_codes,
    )
    latest_run = _resolve_covering_image_index_run(
        store,
        model_name=provider_name,
        image_version=image_version,
        set_codes=set_codes,
        source_stats=source_stats,
    )

    rebuild = False
    reason: str | None = None
    if latest_run is None:
        rebuild = True
        reason = "image index has not been built yet or does not cover the current scope"

    if rebuild:
        if verbose:
            print(f"[mtg-card-intel] Rebuilding image index because {reason}.")
        return build_image_index_impl(
            store,
            image_version=image_version,
            set_codes=set_codes,
            rebuild=True,
            verbose=verbose,
            settings=settings,
            provider=image_provider,
        )

    if verbose:
        print("[mtg-card-intel] Image index is already fresh; skipping rebuild.")
    return IndexReport(
        provider=provider_name,
        collection_name=settings.art_collection_name,
        indexed_count=int(latest_run["indexed_count"] or 0),
        rebuilt=False,
    )


def _resolve_covering_image_index_run(
    store: SQLiteStore,
    *,
    model_name: str,
    image_version: str,
    set_codes: list[str] | None,
    source_stats: dict[str, Any],
):
    """Return the newest completed image-index run that covers the requested scope."""

    requested_scope = set(set_codes or [])
    exact_run = store.get_latest_completed_image_index_run(
        model_name=model_name,
        image_version=image_version,
        set_scope=set_codes,
    )
    if _image_index_run_is_valid(exact_run, requested_scope=requested_scope, source_stats=source_stats):
        return exact_run
    if not requested_scope:
        return None

    for row in store.list_completed_image_index_runs(
        model_name=model_name,
        image_version=image_version,
    ):
        if _image_index_run_is_valid(
            row,
            requested_scope=requested_scope,
            source_stats=source_stats,
        ):
            return row
    return None


def _image_index_run_is_valid(
    row,
    *,
    requested_scope: set[str],
    source_stats: dict[str, Any],
) -> bool:
    """Return whether one completed image-index run is fresh for the requested scope."""

    if row is None:
        return False
    run_scope = set(json.loads(row["set_scope"] or "[]"))
    if requested_scope and run_scope and not requested_scope.issubset(run_scope):
        return False
    latest_downloaded_at = source_stats.get("latest_downloaded_at")
    if latest_downloaded_at and row["ended_at"] and latest_downloaded_at > row["ended_at"]:
        return False
    cached_count = int(source_stats.get("cached_count") or 0)
    if run_scope == requested_scope:
        return int(row["indexed_count"] or 0) == cached_count
    return int(row["indexed_count"] or 0) >= cached_count


def find_card_by_name(
    name: str, fuzzy: bool = True, settings: Settings | None = None
) -> CardRecord | None:
    """Find a single card by exact, partial, or fuzzy name lookup."""

    settings = settings or get_settings()
    store = SQLiteStore(settings.database_path)
    exact = store.fetch_card_by_name(name)
    if exact is not None or not fuzzy:
        return exact

    partial = store.search_name_like(name, limit=5)
    if partial:
        return partial[0]

    names = store.fetch_all_names()
    matches = get_close_matches(name, names, n=1, cutoff=0.6)
    return store.fetch_card_by_name(matches[0]) if matches else None


def _result_group_key(card: CardRecord) -> str:
    return card.oracle_id or card.scryfall_id


def _representative_card(
    store: SQLiteStore, card: CardRecord, filters: dict[str, Any] | None = None
) -> CardRecord:
    if card.oracle_id:
        representative = store.fetch_earliest_printing_by_oracle_id(card.oracle_id, filters=filters)
        if representative is not None:
            return representative
    return card


def _dedupe_matches(
    store: SQLiteStore,
    matches: list[CardMatch],
    *,
    top_k: int,
    filters: dict[str, Any] | None = None,
    prefer_higher_score: bool = True,
) -> list[CardMatch]:
    grouped: dict[str, CardMatch] = {}
    for match in matches:
        key = _result_group_key(match.card)
        current = grouped.get(key)
        if current is None:
            grouped[key] = CardMatch(
                card=_representative_card(store, match.card, filters=filters),
                score=match.score,
                mode=match.mode,
                explanation=match.explanation,
            )
            continue

        better = match.score > current.score if prefer_higher_score else match.score < current.score
        if better:
            grouped[key] = CardMatch(
                card=_representative_card(store, match.card, filters=filters),
                score=match.score,
                mode=match.mode,
                explanation=match.explanation,
            )

    deduped = list(grouped.values())
    deduped.sort(key=lambda item: (-item.score, item.card.released_at or "", item.card.name))
    return deduped[:top_k]


def _merge_filters(
    filters: dict[str, Any] | None,
    *,
    colors: list[str] | None = None,
    color_identity: list[str] | None = None,
    cmc: int | float | None = None,
    cmc_min: int | float | None = None,
    cmc_max: int | float | None = None,
    mv: int | float | None = None,
    mv_min: int | float | None = None,
    mv_max: int | float | None = None,
    types: list[str] | None = None,
    subtypes: list[str] | None = None,
    rarity: str | None = None,
    set_code: str | None = None,
    set_codes: list[str] | None = None,
    legality_format: str | None = None,
    has_image: bool | None = None,
    keywords: list[str] | None = None,
) -> dict[str, Any] | None:
    merged = dict(filters or {})

    if colors is not None:
        merged["colors"] = colors
    if color_identity is not None:
        merged["color_identity"] = color_identity
    if types is not None:
        merged["types"] = types
    if subtypes is not None:
        merged["subtypes"] = subtypes
    if rarity is not None:
        merged["rarity"] = rarity
    if set_code is not None:
        merged["set_code"] = set_code
    if set_codes is not None:
        merged["set_codes"] = set_codes
    if legality_format is not None:
        merged["legality_format"] = legality_format
    if has_image is not None:
        merged["has_image"] = has_image
    if keywords is not None:
        merged["keywords"] = keywords

    exact_cmc = mv if mv is not None else cmc
    lower_cmc = mv_min if mv_min is not None else cmc_min
    upper_cmc = mv_max if mv_max is not None else cmc_max
    if exact_cmc is not None:
        merged["cmc_min"] = exact_cmc
        merged["cmc_max"] = exact_cmc
    if lower_cmc is not None:
        merged["cmc_min"] = lower_cmc
    if upper_cmc is not None:
        merged["cmc_max"] = upper_cmc

    return merged or None


def by_name(
    query: str,
    top_k: int = 10,
    filters: dict[str, Any] | None = None,
    settings: Settings | None = None,
) -> list[CardMatch]:
    """Return lexical name matches, grouped by oracle ID when possible."""

    settings = settings or get_settings()
    store = SQLiteStore(settings.database_path)
    results: list[CardMatch] = []
    exact = store.fetch_card_by_name(query, filters=filters)
    if exact:
        results.append(
            CardMatch(
                card=exact,
                score=1.0,
                mode="name",
                explanation="Exact card name match",
            )
        )
    for index, record in enumerate(store.search_name_like(query, limit=top_k * 3, filters=filters)):
        if exact and record.scryfall_id == exact.scryfall_id:
            continue
        score = max(0.5, 0.95 - index * 0.05)
        results.append(
            CardMatch(
                card=record,
                score=score,
                mode="name",
                explanation="Partial card name match",
            )
        )
    return _dedupe_matches(store, results, top_k=top_k, filters=filters)


def by_filters(
    filters: dict[str, Any], top_k: int = 50, settings: Settings | None = None
) -> list[CardMatch]:
    """Return cards matched only by structured metadata filters."""

    settings = settings or get_settings()
    store = SQLiteStore(settings.database_path)
    results = [
        CardMatch(
            card=card,
            score=1.0,
            mode="filters",
            explanation="Structured metadata filter match",
        )
        for card in store.filter_cards(filters, limit=top_k * 5)
    ]
    return _dedupe_matches(store, results, top_k=top_k, filters=filters)


def by_oracle_text(
    query: str,
    filters: dict[str, Any] | None = None,
    top_k: int = 10,
    settings: Settings | None = None,
) -> list[CardMatch]:
    """Run literal Oracle-text search using the FTS lexical index."""

    settings = settings or get_settings()
    store = SQLiteStore(settings.database_path)
    hits = store.search_fts(
        query,
        limit=max(top_k * 5, top_k),
        filters=filters,
        columns=("oracle_text",),
    )
    results = [
        CardMatch(
            card=card,
            score=score,
            mode="oracle",
            explanation="Literal Oracle text match",
        )
        for card, score in hits
    ]
    return _dedupe_matches(store, results, top_k=top_k, filters=filters)


def by_text_semantics(
    query: str,
    filters: dict[str, Any] | None = None,
    top_k: int = 10,
    min_score: float | None = None,
    provider: str | EmbeddingProvider | None = "local",
    settings: Settings | None = None,
    normalize_mtg_lingo: bool = False,
) -> list[CardMatch]:
    """Run semantic retrieval against the text embedding collection."""

    settings = settings or get_settings()
    threshold = min_score if min_score is not None else settings.semantic_score_threshold
    store = SQLiteStore(settings.database_path)
    allowed_ids = store.filter_card_ids(filters) if filters else None
    normalized_query: NormalizedQuery | None = None
    semantic_query_text = query
    if normalize_mtg_lingo:
        normalized_query = normalize_mtg_query(query)
        semantic_query_text = normalized_query.semantic_query or query
    raw = semantic_query(
        semantic_query_text,
        top_k=max(top_k * 5, top_k),
        where=_semantic_where(filters),
        provider=provider,
        settings=settings,
    )

    ids = raw.get("ids", [[]])[0]
    distances = raw.get("distances", [[]])[0]
    docs = raw.get("documents", [[]])[0]
    results: list[CardMatch] = []
    for card_id, distance, document in zip(ids, distances, docs):
        if allowed_ids is not None and card_id not in allowed_ids:
            continue
        card = store.fetch_card_by_id(card_id)
        if card is None:
            continue
        score = max(0.0, 1.0 - float(distance))
        if score < threshold:
            continue
        explanation = f"Semantic match with cosine-derived score {score:.3f}"
        if document:
            explanation += "; indexed from composite card text"
        if normalized_query and normalized_query.detected_concepts:
            explanation += (
                "; lingo-normalized query="
                f"{normalized_query.normalized_query!r}"
            )
        results.append(
            CardMatch(
                card=card,
                score=score,
                mode="semantic",
                explanation=explanation,
            )
        )

    if normalized_query and normalized_query.detected_concepts and normalized_query.lexical_expansions:
        return _merge_lingo_semantic_results(
            store,
            semantic_matches=results,
            normalized_query=normalized_query,
            filters=filters,
            top_k=top_k,
        )

    return _dedupe_matches(store, results, top_k=top_k, filters=filters)


def _lingo_strength_bonus(strength: str) -> float:
    """Return a small reranking bonus for one MTG-lingo concept strength."""

    return {
        "high": 0.05,
        "medium": 0.03,
        "low": 0.01,
    }.get(strength, 0.0)


def _fts_phrase_query(text: str) -> str:
    """Return one safe FTS phrase query for internal lexical expansions."""

    return '"' + text.replace('"', '""') + '"'


def _strip_lingo_query_fragment(explanation: str | None) -> str | None:
    """Remove any embedded lingo-normalized query note from one explanation string."""

    if not explanation:
        return explanation
    cleaned = re.sub(r";\s*lingo-normalized query=.*$", "", explanation).strip()
    return cleaned or None


def _mass_removal_boost(card: CardRecord, lexical_hits: list[str]) -> tuple[float, float, str | None]:
    """Return a concept-specific floor and bonus for mass-removal Oracle wording."""

    oracle_text = normalize_text(card.oracle_text or "")
    strong_patterns = (
        "destroy all creatures",
        "exile all creatures",
        "all creatures get -",
        "each creature gets -",
    )
    medium_patterns = (
        "destroy all",
        "exile all",
    )

    if any(pattern in oracle_text for pattern in strong_patterns):
        return 0.78, 0.24, "mass-removal concept boost applied"
    if any(pattern in oracle_text for pattern in medium_patterns):
        return 0.68, 0.16, "mass-removal concept boost applied"
    if len(lexical_hits) >= 2:
        return 0.64, 0.12, "mass-removal concept boost applied"
    if lexical_hits:
        return 0.60, 0.08, "mass-removal concept boost applied"
    return 0.0, 0.0, None


def _lingo_candidate_adjustments(
    card: CardRecord,
    *,
    detected_concepts: set[str],
    lexical_hits: list[str],
) -> tuple[float, float, list[str]]:
    """Return concept-specific score floor, bonus, and explanation notes."""

    floor = 0.0
    bonus = 0.0
    notes: list[str] = []

    if "mass_removal" in detected_concepts:
        concept_floor, concept_bonus, note = _mass_removal_boost(card, lexical_hits)
        floor = max(floor, concept_floor)
        bonus = max(bonus, concept_bonus)
        if note:
            notes.append(note)

    return floor, bonus, notes


def _merge_lingo_semantic_results(
    store: SQLiteStore,
    *,
    semantic_matches: list[CardMatch],
    normalized_query: NormalizedQuery,
    filters: dict[str, Any] | None,
    top_k: int,
) -> list[CardMatch]:
    """Merge semantic candidates with MTG-lingo lexical Oracle-text hits.

    This is a deliberately simple heuristic pass: semantic retrieval remains the base
    signal, and enabled MTG-lingo lexical expansions can promote cards whose Oracle text
    matches the concept wording more directly.
    """

    entries_by_id = {entry.concept_id: entry for entry in get_mtg_lingo_entries()}
    detected_entries = [
        entries_by_id[concept_id]
        for concept_id in normalized_query.detected_concepts
        if concept_id in entries_by_id
    ]
    detected_concepts = {entry.concept_id for entry in detected_entries}
    concept_bonus = max(
        (_lingo_strength_bonus(entry.strength) for entry in detected_entries),
        default=0.0,
    )

    merged: dict[str, dict[str, Any]] = defaultdict(
        lambda: {
            "card": None,
            "semantic_score": 0.0,
            "semantic_explanation": None,
            "lexical_hits": set(),
        }
    )

    for match in semantic_matches:
        key = _result_group_key(match.card)
        payload = merged[key]
        representative = _representative_card(store, match.card, filters=filters)
        payload["card"] = representative
        if match.score >= payload["semantic_score"]:
            payload["semantic_score"] = match.score
            payload["semantic_explanation"] = match.explanation

    lexical_limit = max(top_k * 5, top_k)
    for expansion in normalized_query.lexical_expansions:
        lexical_hits = store.search_fts(
            _fts_phrase_query(expansion),
            limit=lexical_limit,
            filters=filters,
            columns=("oracle_text",),
        )
        for card, _score in lexical_hits:
            key = _result_group_key(card)
            payload = merged[key]
            payload["card"] = _representative_card(store, card, filters=filters)
            payload["lexical_hits"].add(expansion)

    results: list[CardMatch] = []
    for payload in merged.values():
        card = payload["card"]
        if card is None:
            continue

        semantic_score = float(payload["semantic_score"] or 0.0)
        lexical_hits = sorted(payload["lexical_hits"])
        lexical_hit_count = len(lexical_hits)
        concept_floor, concept_specific_bonus, concept_notes = _lingo_candidate_adjustments(
            card,
            detected_concepts=detected_concepts,
            lexical_hits=lexical_hits,
        )

        if lexical_hit_count:
            lexical_bonus = (
                0.12
                + (0.04 * max(0, lexical_hit_count - 1))
                + concept_bonus
                + concept_specific_bonus
            )
            if semantic_score > 0.0:
                score = min(0.999, max(semantic_score + lexical_bonus, concept_floor))
            else:
                score = min(0.999, max(0.28 + lexical_bonus, concept_floor))
        else:
            score = semantic_score

        explanation_parts: list[str] = []
        if semantic_score > 0.0:
            explanation_parts.append(
                _strip_lingo_query_fragment(payload["semantic_explanation"])
                or f"Semantic match with cosine-derived score {semantic_score:.3f}"
            )
        if lexical_hits:
            explanation_parts.append(
                "Oracle-text lingo hits=" + repr(", ".join(lexical_hits))
            )
        explanation_parts.extend(concept_notes)
        explanation_parts.append(
            f"lingo-normalized query={normalized_query.normalized_query!r}"
        )

        results.append(
            CardMatch(
                card=card,
                score=score,
                mode="semantic",
                explanation="; ".join(explanation_parts),
            )
        )

    results.sort(key=lambda item: (-item.score, item.card.released_at or "", item.card.name))
    return results[:top_k]


def _semantic_where(filters: dict[str, Any] | None) -> dict[str, Any] | None:
    """Build a Chroma metadata filter for semantic queries when possible.

    The current Chroma metadata schema stores only a small subset of fields.
    For now we push `set_codes` down into Chroma so scoped semantic search is
    ranked within the selected sets instead of globally and filtered later.
    """

    if not filters:
        return None
    set_codes = [code for code in filters.get("set_codes", []) if code]
    if not set_codes:
        return None
    if len(set_codes) == 1:
        return {"set_code": set_codes[0]}
    return {"$or": [{"set_code": code} for code in set_codes]}


def _image_where(set_codes: list[str] | None, image_version: str) -> dict[str, Any]:
    """Build a Chroma metadata filter for image-query retrieval."""

    clauses: list[dict[str, Any]] = [{"image_version": image_version}]
    if set_codes:
        if len(set_codes) == 1:
            clauses.append({"set_code": set_codes[0]})
        else:
            clauses.append({"$or": [{"set_code": code} for code in set_codes]})
    if len(clauses) == 1:
        return clauses[0]
    return {"$and": clauses}


def by_hybrid(
    query: str,
    filters: dict[str, Any] | None = None,
    top_k: int = 10,
    min_score: float | None = None,
    provider: str | EmbeddingProvider | None = "local",
    settings: Settings | None = None,
) -> list[CardMatch]:
    """Combine lexical and semantic scores into one ranked result list."""

    settings = settings or get_settings()
    store = SQLiteStore(settings.database_path)
    lexical_hits = store.search_fts(query, limit=max(top_k * 5, top_k), filters=filters)
    semantic_hits = by_text_semantics(
        query,
        filters=filters,
        top_k=max(top_k * 5, top_k),
        min_score=min_score,
        provider=provider,
        settings=settings,
    )

    merged: dict[str, dict[str, Any]] = defaultdict(
        lambda: {"card": None, "lexical": 0.0, "semantic": 0.0}
    )
    for card, score in lexical_hits:
        key = _result_group_key(card)
        payload = merged[key]
        representative = _representative_card(store, card, filters=filters)
        payload["card"] = representative
        payload["lexical"] = max(payload["lexical"], score)
    for match in semantic_hits:
        key = _result_group_key(match.card)
        payload = merged[key]
        representative = _representative_card(store, match.card, filters=filters)
        payload["card"] = representative
        payload["semantic"] = max(payload["semantic"], match.score)

    hints = infer_gameplay_hints(query)
    results: list[CardMatch] = []
    for payload in merged.values():
        card = payload["card"]
        if card is None:
            continue
        score = payload["semantic"] * 0.7 + payload["lexical"] * 0.3
        explanation = (
            f"Hybrid score from semantic={payload['semantic']:.3f} "
            f"and lexical={payload['lexical']:.3f}"
        )
        if any(hints.values()):
            explanation += f"; gameplay hints={{{', '.join(label for label, active in hints.items() if active)}}}"
        results.append(
            CardMatch(
                card=card,
                score=score,
                mode="hybrid",
                explanation=explanation,
            )
        )

    results.sort(key=lambda item: item.score, reverse=True)
    return results[:top_k]


def find_cards(
    filters: dict[str, Any] | None = None,
    top_k: int = 10,
    min_score: float | None = None,
    provider: str | EmbeddingProvider | None = "local",
    settings: Settings | None = None,
    *,
    name: str | None = None,
    oracle: str | None = None,
    semantic: str | None = None,
    colors: list[str] | None = None,
    color_identity: list[str] | None = None,
    cmc: int | float | None = None,
    cmc_min: int | float | None = None,
    cmc_max: int | float | None = None,
    mv: int | float | None = None,
    mv_min: int | float | None = None,
    mv_max: int | float | None = None,
    types: list[str] | None = None,
    subtypes: list[str] | None = None,
    rarity: str | None = None,
    set_code: str | None = None,
    set_codes: list[str] | None = None,
    legality_format: str | None = None,
    has_image: bool | None = None,
    keywords: list[str] | None = None,
    normalize_mtg_lingo: bool = False,
) -> list[CardMatch]:
    """Retrieve cards through one structured search selector plus optional filters.

    Exactly one of ``name=``, ``oracle=``, or ``semantic=`` may be
    provided. If none is provided, the function falls back to filter-only search.
    Results are grouped by oracle identity and prefer the earliest printing.
    """

    merged_filters = _merge_filters(
        filters,
        colors=colors,
        color_identity=color_identity,
        cmc=cmc,
        cmc_min=cmc_min,
        cmc_max=cmc_max,
        mv=mv,
        mv_min=mv_min,
        mv_max=mv_max,
        types=types,
        subtypes=subtypes,
        rarity=rarity,
        set_code=set_code,
        set_codes=set_codes,
        legality_format=legality_format,
        has_image=has_image,
        keywords=keywords,
    )

    search_fields = [
        name is not None,
        oracle is not None,
        semantic is not None,
    ]
    if sum(search_fields) > 1:
        raise ValueError("Provide only one of name=, oracle=, or semantic=")

    if name is not None:
        return by_name(name, top_k=top_k, filters=merged_filters, settings=settings)
    if oracle is not None:
        return by_oracle_text(oracle, filters=merged_filters, top_k=top_k, settings=settings)
    if semantic is not None:
        return by_text_semantics(
            semantic,
            filters=merged_filters,
            top_k=top_k,
            min_score=min_score,
            provider=provider,
            settings=settings,
            normalize_mtg_lingo=normalize_mtg_lingo,
        )

    if merged_filters:
        return by_filters(merged_filters, top_k=top_k, settings=settings)
    raise ValueError("find_cards() requires name=, oracle=, semantic=, or filters")


def find_cards_by_art_tag(
    tag: str, top_k: int = 20, settings: Settings | None = None
) -> list[CardMatch]:
    """Return cards whose cached art tags match the requested tag."""

    settings = settings or get_settings()
    store = SQLiteStore(settings.database_path)
    results = [
        CardMatch(
            card=card,
            score=1.0,
            mode="art_tag",
            explanation=f"Matched art tag '{tag.lower()}'",
        )
        for card in store.fetch_cards_by_tag("art", tag, limit=top_k * 5)
    ]
    return _dedupe_matches(store, results, top_k=top_k)


def find_cards_by_image_query(
    query: str,
    top_k: int = 20,
    set_codes: list[str] | None = None,
    colors: list[str] | None = None,
    color_identity: list[str] | None = None,
    mana_value: int | float | None = None,
    mana_value_min: int | float | None = None,
    mana_value_max: int | float | None = None,
    min_score: float | None = None,
    settings: Settings | None = None,
    provider: str | ImageEmbeddingProvider | None = None,
    image_version: str = "art_crop",
) -> list[CardMatch]:
    """Return cards whose cached art best matches a text concept query."""

    settings = settings or get_settings()
    threshold = min_score if min_score is not None else settings.image_score_threshold
    store = SQLiteStore(settings.database_path)
    raw = image_query(
        query,
        top_k=max(top_k * 10, top_k),
        where=_image_where(set_codes, image_version),
        provider=provider,
        settings=settings,
    )

    filters = _merge_filters(
        None,
        colors=colors,
        color_identity=color_identity,
        mv=mana_value,
        mv_min=mana_value_min,
        mv_max=mana_value_max,
        set_codes=set_codes,
    )
    return _image_matches_from_raw(
        raw,
        store=store,
        top_k=top_k,
        image_version=image_version,
        threshold=threshold,
        filters=filters,
        mode="image_semantic",
        explanation_prefix="Image concept match",
    )


def _image_matches_from_raw(
    raw: dict[str, Any],
    *,
    store: SQLiteStore,
    top_k: int,
    image_version: str,
    threshold: float,
    filters: dict[str, Any] | None = None,
    mode: str,
    explanation_prefix: str,
    exclude_oracle_ids: set[str] | None = None,
) -> list[CardMatch]:
    """Convert raw image-index query payloads into deduped card matches."""

    ids = raw.get("ids", [[]])[0]
    distances = raw.get("distances", [[]])[0]
    metadatas = raw.get("metadatas", [[]])[0]
    results: list[CardMatch] = []
    excluded = exclude_oracle_ids or set()
    for image_id, distance, metadata in zip(ids, distances, metadatas):
        del image_id
        card_id = (metadata or {}).get("card_id")
        if not card_id:
            continue
        card = store.fetch_card_by_id(card_id)
        if card is None:
            continue
        if not _card_matches_filters(card, filters):
            continue
        if card.oracle_id and card.oracle_id in excluded:
            continue
        score = max(0.0, 1.0 - float(distance))
        if score < threshold:
            continue
        explanation = (
            f"{explanation_prefix} with cosine-derived score {score:.3f} "
            f"from {image_version}"
        )
        results.append(
            CardMatch(
                card=card,
                score=score,
                mode=mode,
                explanation=explanation,
            )
        )
    return _dedupe_matches(store, results, top_k=top_k, filters=filters)


def _card_matches_filters(card: CardRecord, filters: dict[str, Any] | None) -> bool:
    """Return whether one already-loaded card satisfies the supported filter subset."""

    if not filters:
        return True
    if set_codes := filters.get("set_codes"):
        if card.set_code not in set_codes:
            return False
    elif set_code := filters.get("set_code"):
        if card.set_code != set_code:
            return False
    if colors := filters.get("colors"):
        if not set(colors).issubset(set(card.colors or [])):
            return False
    if color_identity := filters.get("color_identity"):
        if not set(color_identity).issubset(set(card.color_identity or [])):
            return False
    cmc_value = float(card.cmc) if card.cmc is not None else None
    if filters.get("cmc_min") is not None:
        if cmc_value is None or cmc_value < float(filters["cmc_min"]):
            return False
    if filters.get("cmc_max") is not None:
        if cmc_value is None or cmc_value > float(filters["cmc_max"]):
            return False
    return True


def find_cards_by_similar_image(
    query_image_path: str | Path,
    top_k: int = 20,
    set_codes: list[str] | None = None,
    colors: list[str] | None = None,
    color_identity: list[str] | None = None,
    mana_value: int | float | None = None,
    mana_value_min: int | float | None = None,
    mana_value_max: int | float | None = None,
    min_score: float | None = None,
    settings: Settings | None = None,
    provider: str | ImageEmbeddingProvider | None = None,
    image_version: str = "art_crop",
) -> list[CardMatch]:
    """Return cards whose cached art best matches a local reference image."""

    settings = settings or get_settings()
    image_path = Path(query_image_path)
    if not image_path.exists():
        raise FileNotFoundError(f"Query image not found: {image_path}")

    threshold = min_score if min_score is not None else settings.image_score_threshold
    filters = _merge_filters(
        None,
        colors=colors,
        color_identity=color_identity,
        mv=mana_value,
        mv_min=mana_value_min,
        mv_max=mana_value_max,
        set_codes=set_codes,
    )
    store = SQLiteStore(settings.database_path)
    image_provider = resolve_image_provider(provider=provider, settings=settings)
    try:
        query_embedding = image_provider.embed_images([str(image_path)])[0]
    except (OSError, ValueError, RuntimeError) as exc:
        suffix = image_path.suffix.lower() or "unknown"
        raise ValueError(
            "Unsupported or unreadable reference image. "
            f"Received {suffix} and could not decode it locally. "
            "Please convert it to JPEG or PNG and try again."
        ) from exc
    raw = image_query_by_embedding(
        query_embedding,
        top_k=max(top_k * 10, top_k),
        where=_image_where(set_codes, image_version),
        settings=settings,
    )
    return _image_matches_from_raw(
        raw,
        store=store,
        top_k=top_k,
        image_version=image_version,
        threshold=threshold,
        filters=filters,
        mode="image_similarity",
        explanation_prefix="Image similarity match",
    )


def find_similar_card_art(
    card_id: str,
    top_k: int = 20,
    set_codes: list[str] | None = None,
    colors: list[str] | None = None,
    color_identity: list[str] | None = None,
    mana_value: int | float | None = None,
    mana_value_min: int | float | None = None,
    mana_value_max: int | float | None = None,
    min_score: float | None = None,
    settings: Settings | None = None,
    provider: str | ImageEmbeddingProvider | None = None,
    image_version: str = "art_crop",
    exclude_self: bool = True,
) -> list[CardMatch]:
    """Return cards whose cached art is similar to one cached card image."""

    settings = settings or get_settings()
    store = SQLiteStore(settings.database_path)
    card = store.fetch_card_by_id(card_id)
    if card is None:
        raise ValueError(f"Unknown card_id={card_id!r}")

    preferred_paths = store.fetch_preferred_image_paths(
        [card_id],
        preferred_versions=(image_version,),
    )
    local_path = preferred_paths.get(card_id)
    if not local_path:
        raise ValueError(
            f"No cached {image_version} image is available for card_id={card_id!r}"
        )
    local_path = resolve_cached_image_path(local_path)
    if not local_path or not Path(local_path).exists():
        raise FileNotFoundError(
            f"Cached {image_version} image is not available on disk for card_id={card_id!r}"
        )

    threshold = min_score if min_score is not None else settings.image_score_threshold
    filters = _merge_filters(
        None,
        colors=colors,
        color_identity=color_identity,
        mv=mana_value,
        mv_min=mana_value_min,
        mv_max=mana_value_max,
        set_codes=set_codes,
    )
    image_provider = resolve_image_provider(provider=provider, settings=settings)
    query_embedding = image_provider.embed_images([local_path])[0]
    raw = image_query_by_embedding(
        query_embedding,
        top_k=max(top_k * 10, top_k),
        where=_image_where(set_codes, image_version),
        settings=settings,
    )
    exclude_oracle_ids = {card.oracle_id} if exclude_self and card.oracle_id else set()
    return _image_matches_from_raw(
        raw,
        store=store,
        top_k=top_k,
        image_version=image_version,
        threshold=threshold,
        filters=filters,
        mode="image_similarity",
        explanation_prefix="Image similarity match from reference image",
        exclude_oracle_ids=exclude_oracle_ids,
    )
