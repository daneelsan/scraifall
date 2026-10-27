"""Utilities for preparing MTG card text for lexical and semantic search."""

from __future__ import annotations

import json
import re
from typing import Any

_GAMEPLAY_PATTERNS = {
    "destroy": re.compile(r"\bdestroy\b", re.IGNORECASE),
    "counter": re.compile(r"\bcounter\b", re.IGNORECASE),
    "draw": re.compile(r"\bdraw\b", re.IGNORECASE),
    "exile": re.compile(r"\bexile\b", re.IGNORECASE),
    "gain_life": re.compile(r"\bgain\s+\d*\s*life\b|\bgain\s+life\b", re.IGNORECASE),
}

_MECHANIC_PATTERNS = {
    "removal": re.compile(r"\bdestroy\b|\bexile\b", re.IGNORECASE),
    "counterspell": re.compile(r"\bcounter target spell\b|\bcounter\b", re.IGNORECASE),
    "card_draw": re.compile(r"\bdraw\b", re.IGNORECASE),
    "lifegain": re.compile(r"\bgain\s+\d*\s*life\b|\bgain\s+life\b", re.IGNORECASE),
    "token_generation": re.compile(r"\bcreate\b.*\btoken\b|\btoken\b", re.IGNORECASE),
    "mana_generation": re.compile(r"\badd\b\s+\{", re.IGNORECASE),
    "discard": re.compile(r"\bdiscard\b", re.IGNORECASE),
    "recursion": re.compile(
        r"return target .* from your graveyard|from your graveyard to your hand|from your graveyard to the battlefield",
        re.IGNORECASE,
    ),
    "burn": re.compile(r"deals? \d+ damage|damage to any target|damage to target", re.IGNORECASE),
}

_TARGET_PATTERNS = {
    "creature": re.compile(r"\bcreature\b", re.IGNORECASE),
    "spell": re.compile(r"\bspell\b", re.IGNORECASE),
    "permanent": re.compile(r"\bpermanent\b", re.IGNORECASE),
    "player": re.compile(r"\bplayer\b|\bopponent\b", re.IGNORECASE),
    "artifact": re.compile(r"\bartifact\b", re.IGNORECASE),
    "enchantment": re.compile(r"\benchantment\b", re.IGNORECASE),
    "planeswalker": re.compile(r"\bplaneswalker\b", re.IGNORECASE),
    "graveyard": re.compile(r"\bgraveyard\b", re.IGNORECASE),
}


def stable_json(value: Any) -> str:
    """Serialize a Python value into stable, compact JSON text."""

    return json.dumps(value if value is not None else {}, sort_keys=True, ensure_ascii=False)


def normalize_text(text: str | None) -> str:
    """Collapse whitespace and normalize missing text values to empty strings."""

    if not text:
        return ""
    text = text.replace("\n", " ")
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def metadata_phrases(card: dict[str, Any]) -> list[str]:
    """Build short metadata phrases that enrich lexical and semantic text."""

    parts: list[str] = []
    if card.get("colors"):
        parts.append("colors " + " ".join(card["colors"]))
    if card.get("color_identity"):
        parts.append("color identity " + " ".join(card["color_identity"]))
    if card.get("keywords"):
        parts.append("keywords " + " ".join(card["keywords"]))
    if card.get("rarity"):
        parts.append(f"rarity {card['rarity']}")
    if card.get("set"):
        parts.append(f"set {card['set']}")
    if card.get("layout"):
        parts.append(f"layout {card['layout']}")
    return parts


def build_search_text(card: dict[str, Any]) -> str:
    """Build the lexical search text stored in SQLite and FTS."""

    chunks = [
        normalize_text(card.get("name")),
        normalize_text(card.get("type_line")),
        normalize_text(card.get("oracle_text")),
        " ".join(card.get("keywords") or []),
        normalize_text(card.get("flavor_text")),
        " ".join(metadata_phrases(card)),
    ]
    return normalize_text(" ".join(part for part in chunks if part))


def _match_labels(text: str, pattern_map: dict[str, re.Pattern[str]]) -> list[str]:
    """Return sorted labels whose patterns match the normalized text."""

    normalized = normalize_text(text)
    if not normalized:
        return []
    return sorted(label for label, pattern in pattern_map.items() if pattern.search(normalized))


def extract_mechanics(card: dict[str, Any]) -> list[str]:
    """Derive lightweight gameplay-mechanic labels from card text."""

    oracle_text = normalize_text(card.get("oracle_text"))
    return _match_labels(oracle_text, _MECHANIC_PATTERNS)


def extract_targets(card: dict[str, Any]) -> list[str]:
    """Derive lightweight target-domain labels from card text."""

    text = " ".join(
        part
        for part in [normalize_text(card.get("type_line")), normalize_text(card.get("oracle_text"))]
        if part
    )
    return _match_labels(text, _TARGET_PATTERNS)


def build_embedding_text(card: dict[str, Any]) -> str:
    """Build a lightly structured semantic text representation for embeddings."""

    fields: list[str] = []

    def add(label: str, value: str | None) -> None:
        normalized = normalize_text(value)
        if normalized:
            fields.append(f"{label}: {normalized}")

    def add_list(label: str, values: list[str] | None) -> None:
        cleaned = [normalize_text(value) for value in values or [] if normalize_text(value)]
        if cleaned:
            fields.append(f"{label}: {', '.join(cleaned)}")

    add("name", card.get("name"))
    add("type", card.get("type_line"))
    add("oracle", card.get("oracle_text"))
    add_list("keywords", card.get("keywords") or [])
    add_list("mechanics", extract_mechanics(card))
    add_list("targets", extract_targets(card))
    add_list("colors", card.get("colors") or [])
    add_list("color identity", card.get("color_identity") or [])
    if card.get("mana_cost"):
        add("mana cost", str(card.get("mana_cost")))
    if card.get("cmc") is not None:
        add("mana value", str(card.get("cmc")))
    add("flavor", card.get("flavor_text"))
    return "\n".join(fields)


def infer_gameplay_hints(query: str) -> dict[str, bool]:
    """Infer coarse gameplay-intent hints from a natural-language query."""

    query = normalize_text(query)
    return {label: bool(pattern.search(query)) for label, pattern in _GAMEPLAY_PATTERNS.items()}


def coerce_json_list(value: Any) -> list[Any]:
    """Parse a JSON-encoded list and normalize invalid values to ``[]``."""

    if isinstance(value, list):
        return value
    if not value:
        return []
    if isinstance(value, str):
        try:
            decoded = json.loads(value)
        except json.JSONDecodeError:
            return [value]
        return decoded if isinstance(decoded, list) else [decoded]
    return [value]


def coerce_json_dict(value: Any) -> dict[str, Any]:
    """Parse a JSON-encoded mapping and normalize invalid values to ``{}``."""

    if isinstance(value, dict):
        return value
    if not value:
        return {}
    if isinstance(value, str):
        try:
            decoded = json.loads(value)
        except json.JSONDecodeError:
            return {}
        return decoded if isinstance(decoded, dict) else {}
    return {}
