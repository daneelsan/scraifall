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


def build_embedding_text(card: dict[str, Any]) -> str:
    """Build the composite text used for semantic embeddings."""

    return build_search_text(card)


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
