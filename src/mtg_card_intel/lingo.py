"""MTG lingo normalization helpers for semantic query improvement."""

from __future__ import annotations

import re
from dataclasses import replace

from .normalize import normalize_text
from .types import LingoEntry, NormalizedQuery

_MTG_LINGO_SEED: tuple[LingoEntry, ...] = (
    LingoEntry(
        concept_id="mass_removal",
        canonical_label="board wipe",
        aliases=("wrath", "board wipe", "board wipes", "sweeper", "sweepers"),
        semantic_expansion="remove many permanents or clear the battlefield, especially creatures",
        lexical_expansions=(
            "destroy all creatures",
            "exile all creatures",
            "destroy all",
            "exile all",
            "all creatures get",
            "each creature gets",
            "all creatures",
            "each creature",
        ),
        strength="high",
        enabled=True,
        notes="High-value mass-removal vocabulary.",
    ),
    LingoEntry(
        concept_id="single_target_removal",
        canonical_label="spot removal",
        aliases=("spot removal", "hard removal"),
        semantic_expansion="single-target answer that removes a creature or permanent cleanly",
        lexical_expansions=("destroy target", "exile target", "target creature", "target permanent"),
        strength="high",
        enabled=True,
        notes="Use for precise removal rather than board clears.",
    ),
    LingoEntry(
        concept_id="mana_creature",
        canonical_label="mana creatures",
        aliases=("mana dork", "mana dorks", "dork", "dorks"),
        semantic_expansion="creatures that help produce mana repeatedly",
        lexical_expansions=("add mana", "mana creature", "mana producer", "{t}: add"),
        strength="high",
        enabled=True,
        notes="Creature-based mana acceleration.",
    ),
    LingoEntry(
        concept_id="mana_acceleration",
        canonical_label="ramp",
        aliases=("ramp", "mana ramp", "acceleration"),
        semantic_expansion="increase available mana faster than normal land drops",
        lexical_expansions=("search your library for a land", "add mana", "additional land", "treasure token"),
        strength="high",
        enabled=True,
        notes="Broader than creature-only mana generation.",
    ),
    LingoEntry(
        concept_id="temporary_exile_return",
        canonical_label="blink",
        aliases=("blink", "flicker"),
        semantic_expansion="exile and return a permanent to reuse enters-the-battlefield effects",
        lexical_expansions=("exile", "return to the battlefield", "under its owner's control"),
        strength="high",
        enabled=True,
        notes="ETB reuse and protection concept.",
    ),
    LingoEntry(
        concept_id="graveyard_reanimation",
        canonical_label="reanimation",
        aliases=("reanimator", "reanimate", "reanimation"),
        semantic_expansion="return creatures or permanents from the graveyard to the battlefield",
        lexical_expansions=("return target creature card from your graveyard to the battlefield", "from a graveyard"),
        strength="high",
        enabled=True,
        notes="Graveyard-to-battlefield recursion.",
    ),
    LingoEntry(
        concept_id="sacrifice_death_payoff",
        canonical_label="aristocrats",
        aliases=("aristocrats",),
        semantic_expansion="sacrifice creatures for value with death triggers, drain effects, or token fodder",
        lexical_expansions=("sacrifice a creature", "whenever a creature dies", "each opponent loses life", "create a token"),
        strength="high",
        enabled=True,
        notes="Sacrifice and death-trigger archetype cluster.",
    ),
    LingoEntry(
        concept_id="card_selection_draw_discard",
        canonical_label="draw then discard",
        aliases=("loot", "looting", "loot cards"),
        semantic_expansion="draw cards first and then discard cards",
        lexical_expansions=("draw a card, then discard", "draw, then discard"),
        strength="high",
        enabled=True,
        notes="Distinct from rummage.",
    ),
    LingoEntry(
        concept_id="discard_then_draw",
        canonical_label="discard then draw",
        aliases=("rummage", "rummaging"),
        semantic_expansion="discard cards first and then draw cards",
        lexical_expansions=("discard a card, then draw", "discard, then draw"),
        strength="high",
        enabled=True,
        notes="Distinct from loot.",
    ),
    LingoEntry(
        concept_id="self_mill_or_opponent_mill",
        canonical_label="mill",
        aliases=("mill", "self-mill", "self mill"),
        semantic_expansion="put cards from a library into a graveyard",
        lexical_expansions=("put the top", "into their graveyard", "into your graveyard"),
        strength="high",
        enabled=True,
        notes="Library-to-graveyard transfer.",
    ),
    LingoEntry(
        concept_id="direct_damage",
        canonical_label="burn",
        aliases=("burn",),
        semantic_expansion="deal direct damage to creatures, planeswalkers, or players",
        lexical_expansions=("deals damage", "any target", "target creature", "target player"),
        strength="medium",
        enabled=False,
        notes="Kept disabled for V1 because it is broad.",
    ),
    LingoEntry(
        concept_id="direct_damage_to_player",
        canonical_label="go face",
        aliases=("dome", "go face", "burn to the face"),
        semantic_expansion="deal direct damage to an opponent or player directly",
        lexical_expansions=("target opponent", "target player", "each opponent"),
        strength="medium",
        enabled=False,
        notes="More specific than generic burn.",
    ),
    LingoEntry(
        concept_id="global_team_buff",
        canonical_label="anthem",
        aliases=("anthem", "lord effect"),
        semantic_expansion="continuous effect that boosts your team or creature type",
        lexical_expansions=("creatures you control get", "other creatures you control get", "creatures of the chosen type get"),
        strength="medium",
        enabled=False,
        notes="Useful but lower priority than core semantic wins.",
    ),
    LingoEntry(
        concept_id="tribal_strategy",
        canonical_label="typal",
        aliases=("tribal", "typal"),
        semantic_expansion="strategy built around a shared creature type or subtype",
        lexical_expansions=("choose a creature type", "creature type", "shares a creature type"),
        strength="medium",
        enabled=False,
        notes="Held for later because it may overlap many generic creature queries.",
    ),
    LingoEntry(
        concept_id="small_efficient_creature",
        canonical_label="efficient small creature",
        aliases=("bear", "grizzly bear"),
        semantic_expansion="small efficient creature, often around two mana and two power/toughness",
        lexical_expansions=(),
        strength="low",
        enabled=False,
        notes="Too fuzzy for V1 activation.",
    ),
    LingoEntry(
        concept_id="tall_single_threat",
        canonical_label="voltron",
        aliases=("voltron",),
        semantic_expansion="build one main creature into a large protected threat with auras or equipment",
        lexical_expansions=("equipped creature", "enchanted creature", "hexproof", "double strike"),
        strength="low",
        enabled=False,
        notes="Archetype-heavy and kept inactive for V1.",
    ),
    LingoEntry(
        concept_id="counterspell_interaction",
        canonical_label="countermagic",
        aliases=("permission", "countermagic"),
        semantic_expansion="interactive spells that stop opposing spells from resolving",
        lexical_expansions=("counter target spell", "counter unless"),
        strength="medium",
        enabled=False,
        notes="Useful later for control-specific semantic search.",
    ),
    LingoEntry(
        concept_id="token_swarm",
        canonical_label="go wide",
        aliases=("go wide", "swarm"),
        semantic_expansion="win by producing many creatures or tokens and attacking with numbers",
        lexical_expansions=("create a token", "for each creature you control"),
        strength="medium",
        enabled=False,
        notes="Held for later so V1 stays conservative.",
    ),
    LingoEntry(
        concept_id="large_threat_strategy",
        canonical_label="stompy",
        aliases=("stompy",),
        semantic_expansion="pressure the opponent with efficient creatures, power, and combat damage",
        lexical_expansions=("trample", "power 4 or greater", "combat damage"),
        strength="low",
        enabled=False,
        notes="Archetype concept kept inactive in V1.",
    ),
    LingoEntry(
        concept_id="spells_matter",
        canonical_label="spellslinger",
        aliases=("spellslinger", "spells-matter"),
        semantic_expansion="strategy that rewards casting many instants, sorceries, or noncreature spells",
        lexical_expansions=("whenever you cast an instant or sorcery", "noncreature spell", "prowess"),
        strength="medium",
        enabled=False,
        notes="Strong later candidate, but outside the conservative seed set.",
    ),
)


def get_mtg_lingo_entries(*, include_disabled: bool = False) -> list[LingoEntry]:
    """Return the curated MTG lingo seed entries."""

    if include_disabled:
        return list(_MTG_LINGO_SEED)
    return [entry for entry in _MTG_LINGO_SEED if entry.enabled]


def normalize_mtg_query(query: str) -> NormalizedQuery:
    """Normalize a natural-language MTG query using enabled lingo concepts."""

    source = normalize_text(query)
    if not source:
        return NormalizedQuery(
            original_query=query,
            normalized_query="",
            semantic_query="",
        )

    lowered = source.lower()
    selected = _detect_enabled_concepts(lowered)
    if not selected:
        return NormalizedQuery(
            original_query=query,
            normalized_query=source,
            semantic_query=source,
        )

    normalized_parts: list[str] = []
    cursor = 0
    detected_concepts: list[str] = []
    lexical_expansions: list[str] = []
    semantic_expansions: list[str] = []
    debug_notes: list[str] = []

    for start, end, alias, entry in selected:
        normalized_parts.append(source[cursor:start])
        normalized_parts.append(entry.canonical_label)
        cursor = end
        detected_concepts.append(entry.concept_id)
        lexical_expansions.extend(entry.lexical_expansions)
        semantic_expansions.append(entry.semantic_expansion)
        debug_notes.append(
            f"matched alias '{alias}' -> {entry.concept_id} ({entry.canonical_label})"
        )
    normalized_parts.append(source[cursor:])
    normalized_query = normalize_text("".join(normalized_parts))

    unique_semantic_expansions = _unique_preserving_order(semantic_expansions)
    semantic_query = normalized_query
    if unique_semantic_expansions:
        semantic_query = (
            f"{normalized_query}; concepts: "
            + "; ".join(unique_semantic_expansions)
        )

    return NormalizedQuery(
        original_query=query,
        detected_concepts=_unique_preserving_order(detected_concepts),
        normalized_query=normalized_query,
        semantic_query=semantic_query,
        lexical_expansions=_unique_preserving_order(list(lexical_expansions)),
        debug_notes=debug_notes,
    )


def _detect_enabled_concepts(lowered_query: str) -> list[tuple[int, int, str, LingoEntry]]:
    """Return non-overlapping alias matches using longest-match-first resolution."""

    candidates: list[tuple[int, int, str, LingoEntry]] = []
    for entry in get_mtg_lingo_entries():
        for alias in sorted(entry.aliases, key=len, reverse=True):
            pattern = _alias_pattern(alias)
            for match in pattern.finditer(lowered_query):
                candidates.append((match.start(), match.end(), alias, entry))

    candidates.sort(key=lambda item: (item[0], -(item[1] - item[0]), item[2]))
    selected: list[tuple[int, int, str, LingoEntry]] = []
    occupied_until = -1
    for candidate in candidates:
        start, end, _, _ = candidate
        if start < occupied_until:
            continue
        selected.append(candidate)
        occupied_until = end
    return selected


def _alias_pattern(alias: str) -> re.Pattern[str]:
    """Compile a boundary-aware alias pattern tolerant of whitespace variation."""

    normalized = normalize_text(alias).lower()
    escaped = re.escape(normalized).replace(r"\ ", r"\s+")
    return re.compile(rf"(?<!\w){escaped}(?!\w)")


def _unique_preserving_order(values: list[str]) -> list[str]:
    """Return input values without duplicates while keeping first-seen order."""

    seen: set[str] = set()
    unique: list[str] = []
    for value in values:
        if value in seen:
            continue
        seen.add(value)
        unique.append(value)
    return unique
