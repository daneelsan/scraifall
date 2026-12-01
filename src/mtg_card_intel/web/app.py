"""FastAPI application factory and routes for the Scraifall web UI."""

from __future__ import annotations

from dataclasses import dataclass
import base64
import cgi
from html import escape
from io import BytesIO
from pathlib import Path
import re
import subprocess
import tempfile
from typing import Any
from urllib.parse import parse_qs, urlencode

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from markupsafe import Markup

from ..config import get_settings
from ..embeddings import (
    DEFAULT_LOCAL_EMBEDDING_MODEL,
    get_embedding_runtime_status,
    get_image_embedding_runtime_status,
)
from ..ingest import get_image_cache_summary
from ..index_state import read_text_index_state
from ..lingo import get_mtg_lingo_entries, normalize_mtg_query
from ..retrieval import (
    _resolve_covering_image_index_run,
    find_card_by_name,
    find_cards,
    find_cards_by_image_query,
    find_cards_by_similar_image,
    find_similar_card_art,
)
from ..storage import SQLiteStore
from ..types import CardMatch, CardRecord, ImageCacheSummary

WEB_ROOT = Path(__file__).resolve().parent
TEMPLATES = Jinja2Templates(directory=str(WEB_ROOT / "templates"))
MANA_SYMBOL_PATTERN = re.compile(r"\{([^}]+)\}")
RARITY_CSS_CLASS = {
    "common": "rarity-common",
    "uncommon": "rarity-uncommon",
    "rare": "rarity-rare",
    "mythic": "rarity-mythic",
    "special": "rarity-special",
    "bonus": "rarity-bonus",
}


@dataclass(slots=True)
class SearchControls:
    """Homepage controls that let users tune the local search behavior."""

    query_mode: str = "name"
    query: str = ""
    name: str = ""
    oracle: str = ""
    semantic: str = ""
    set_codes_input: str = ""
    top_k: int = 6
    page: int = 1
    semantic_min_score: float | None = None
    semantic_min_score_input: str = ""
    normalize_mtg_lingo: bool = False
    fuzzy_name: bool = False
    has_image_only: bool = False
    show_explanations: bool = False


@dataclass(slots=True)
class ArtSearchControls:
    """Controls for the dedicated art concept search page."""

    search_mode: str = "text"
    query: str = ""
    reference_card_id: str = ""
    set_codes_input: str = ""
    top_k: int = 9
    image_min_score: float | None = None
    image_min_score_input: str = ""
    show_match_details: bool = False


def release_year(released_at: str | None) -> str:
    """Return the release year portion of a YYYY-MM-DD date string."""

    if not released_at:
        return ""
    return released_at.split("-", 1)[0]


def image_cache_command(set_codes_input: str | None) -> str:
    """Build the recommended CLI command for caching the current set selection."""

    settings = get_settings()
    set_codes = _parse_set_codes(set_codes_input or "")
    if not set_codes:
        set_codes = list(settings.default_image_sets)
    if not set_codes:
        return (
            "Add one or more set codes first, then run: "
            "uv run scraifall cache-images --corpus --sets LEA"
        )
    joined = ",".join(code.upper() for code in set_codes)
    return f"uv run scraifall cache-images --corpus --sets {joined}"


def semantic_index_command(force: bool = False) -> str:
    """Return the recommended CLI command for semantic-index setup."""

    if force:
        return "uv run scraifall index text --rebuild"
    return "uv run scraifall index text --ensure"


def art_search_setup_command(set_codes_input: str | None) -> str:
    """Return the recommended setup command for scoped art concept search."""

    settings = get_settings()
    set_codes = _parse_set_codes(set_codes_input or "")
    if not set_codes:
        set_codes = list(settings.default_image_sets)
    if not set_codes:
        return (
            "Add one or more set codes first, then run: "
            "uv run scraifall setup image-search --sets LEA"
        )
    joined = ",".join(code.upper() for code in set_codes)
    return f"uv run scraifall setup image-search --sets {joined}"


def _mana_symbol_classes(symbol: str) -> str:
    """Return CSS classes for one mana-like token such as ``R`` or ``2/W``."""

    normalized = symbol.upper().strip()
    classes = ["mana-symbol"]
    if normalized in {"W", "U", "B", "R", "G"}:
        classes.append(f"mana-{normalized.lower()}")
    elif normalized == "C":
        classes.append("mana-c")
    elif normalized == "S":
        classes.append("mana-s")
    elif normalized in {"T", "Q"}:
        classes.append("mana-action")
    elif normalized == "E":
        classes.append("mana-energy")
    elif normalized == "CHAOS":
        classes.append("mana-chaos")
    elif normalized.replace("/", "").isdigit() or normalized.isdigit():
        classes.append("mana-generic")
    elif "/" in normalized or normalized.endswith("P"):
        classes.append("mana-hybrid")
        for color in "wubrg":
            if color.upper() in normalized:
                classes.append(f"mana-accent-{color}")
    else:
        classes.append("mana-generic")
    return " ".join(classes)


def _render_mana_symbol(symbol: str) -> str:
    """Render one mana-like token into a styled HTML span."""

    label_map = {
        "T": "T",
        "Q": "Q",
        "E": "E",
        "CHAOS": "C",
    }
    normalized = symbol.upper().strip()
    label = label_map.get(normalized, normalized)
    classes = _mana_symbol_classes(symbol)
    return (
        f'<span class="{classes}" title="{escape("{" + normalized + "}")}">'
        f"{escape(label)}</span>"
    )


def render_mana_cost(text: str | None) -> Markup:
    """Render a mana-cost string into styled HTML tokens."""

    if not text:
        return Markup("")
    tokens = MANA_SYMBOL_PATTERN.findall(text)
    if not tokens:
        return Markup(f'<span class="mana-text">{escape(text)}</span>')
    rendered = "".join(_render_mana_symbol(token) for token in tokens)
    return Markup(f'<span class="mana-cost">{rendered}</span>')


def render_card_text(text: str | None) -> Markup:
    """Render Oracle-style text with inline mana symbols and line breaks."""

    if not text:
        return Markup("")
    fragments: list[str] = []
    cursor = 0
    for match in MANA_SYMBOL_PATTERN.finditer(text):
        if match.start() > cursor:
            fragments.append(escape(text[cursor : match.start()]).replace("\n", "<br />"))
        fragments.append(_render_mana_symbol(match.group(1)))
        cursor = match.end()
    if cursor < len(text):
        fragments.append(escape(text[cursor:]).replace("\n", "<br />"))
    return Markup("".join(fragments))


def rarity_css_class(rarity: str | None) -> str:
    """Map a Scryfall rarity label to a stable CSS class name."""

    if not rarity:
        return "rarity-default"
    return RARITY_CSS_CLASS.get(rarity.lower(), "rarity-default")


TEMPLATES.env.filters["mana_cost"] = render_mana_cost
TEMPLATES.env.filters["card_text"] = render_card_text
TEMPLATES.env.filters["rarity_class"] = rarity_css_class
TEMPLATES.env.filters["release_year"] = release_year
TEMPLATES.env.globals["image_cache_command"] = image_cache_command
TEMPLATES.env.globals["semantic_index_command"] = semantic_index_command
TEMPLATES.env.globals["art_search_setup_command"] = art_search_setup_command


def _query_flag(request: Request, key: str, *, default: bool = False) -> bool:
    """Return ``True`` when a checkbox-style query parameter is enabled."""

    values = request.query_params.getlist(key)
    if not values:
        return default
    value = values[-1]
    return value.lower() not in {"0", "false", "off", "no", ""}


def _parse_set_codes(raw_value: str) -> list[str]:
    """Parse a comma-delimited list of set codes from the web search form."""

    return [item.strip().lower() for item in raw_value.split(",") if item.strip()]


def _default_image_sets_input(settings=None) -> str:
    """Render the configured default image universe as an uppercase CSV string."""

    active_settings = settings or get_settings()
    return ",".join(code.upper() for code in active_settings.default_image_sets)


def _effective_art_set_codes(controls: ArtSearchControls) -> list[str]:
    """Return the active art-search set scope, using the saved universe as fallback."""

    explicit_set_codes = _parse_set_codes(controls.set_codes_input)
    if explicit_set_codes:
        return explicit_set_codes
    return list(get_settings().default_image_sets)


def _parse_controls(request: Request) -> SearchControls:
    """Parse request query parameters into a typed search-controls object."""

    raw_top_k = request.query_params.get("top_k", "6")
    try:
        top_k = int(raw_top_k)
    except ValueError:
        top_k = 6
    top_k = max(1, min(top_k, 20))

    raw_page = request.query_params.get("page", "1")
    try:
        page = int(raw_page)
    except ValueError:
        page = 1
    page = max(1, page)

    semantic_min_score_input = request.query_params.get("semantic_min_score", "").strip()
    semantic_min_score = None
    if semantic_min_score_input:
        try:
            parsed_min_score = float(semantic_min_score_input)
        except ValueError:
            semantic_min_score = None
        else:
            semantic_min_score = max(0.0, min(parsed_min_score, 1.0))

    query_mode = request.query_params.get("query_mode", "").strip().lower()
    if query_mode not in {"name", "oracle", "semantic"}:
        query_mode = ""

    query = request.query_params.get("query", "").strip()
    name = request.query_params.get("name", "").strip()
    oracle = request.query_params.get("oracle", "").strip()
    semantic = request.query_params.get("semantic", "").strip()

    if query:
        query_mode = query_mode or "name"
        name = query if query_mode == "name" else ""
        oracle = query if query_mode == "oracle" else ""
        semantic = query if query_mode == "semantic" else ""
    else:
        if name:
            query_mode = query_mode or "name"
            query = name
        elif oracle:
            query_mode = query_mode or "oracle"
            query = oracle
        elif semantic:
            query_mode = query_mode or "semantic"
            query = semantic
        else:
            query_mode = query_mode or "name"

    return SearchControls(
        query_mode=query_mode,
        query=query,
        name=name,
        oracle=oracle,
        semantic=semantic,
        set_codes_input=request.query_params.get("set_codes", "").strip(),
        top_k=top_k,
        page=page,
        semantic_min_score=semantic_min_score,
        semantic_min_score_input=semantic_min_score_input,
        normalize_mtg_lingo=(
            _query_flag(
                request,
                "normalize_mtg_lingo",
                default=(query_mode == "semantic"),
            )
            and query_mode == "semantic"
        ),
        fuzzy_name=_query_flag(request, "fuzzy_name"),
        has_image_only=_query_flag(request, "has_image_only"),
        show_explanations=_query_flag(request, "show_explanations"),
    )


def _coerce_query_flag(value: Any) -> bool:
    """Return ``True`` when one incoming form/query value is checkbox-like enabled."""

    if value is None:
        return False
    return str(value).strip().lower() not in {"0", "false", "off", "no", ""}


def _infer_art_search_mode(
    raw_mode: str | None,
    *,
    query: str,
    reference_card_id: str,
    has_upload: bool,
) -> str:
    """Infer the active art-search mode from explicit and legacy inputs."""

    normalized = (raw_mode or "").strip().lower()
    if normalized in {"text", "reference_card", "upload"}:
        return normalized
    if has_upload:
        return "upload"
    if reference_card_id and not query:
        return "reference_card"
    return "text"


def _parse_art_post_body(content_type: str, body: bytes) -> tuple[dict[str, Any], dict[str, Any] | None]:
    """Parse urlencoded or multipart art-search POST bodies without extra deps."""

    if content_type.startswith("multipart/form-data"):
        field_storage = cgi.FieldStorage(
            fp=BytesIO(body),
            environ={
                "REQUEST_METHOD": "POST",
                "CONTENT_TYPE": content_type,
                "CONTENT_LENGTH": str(len(body)),
            },
            keep_blank_values=True,
        )
        values: dict[str, Any] = {}
        uploaded: dict[str, Any] | None = None
        for key in field_storage.keys():
            item = field_storage[key]
            if isinstance(item, list):
                item = item[0]
            if getattr(item, "filename", None):
                file_value = item.file.read() if item.file is not None else b""
                uploaded = {
                    "filename": item.filename,
                    "content_type": item.type,
                    "content": file_value,
                }
            else:
                values[key] = item.value
        return values, uploaded

    parsed = parse_qs(body.decode("utf-8"), keep_blank_values=True)
    values = {key: values[-1] for key, values in parsed.items() if values}
    return values, None


def _parse_art_controls_from_mapping(
    values: Any,
    *,
    has_upload: bool = False,
) -> ArtSearchControls:
    """Parse query or multipart form values into typed art-search controls."""

    raw_top_k = str(values.get("top_k", "9"))
    try:
        top_k = int(raw_top_k)
    except ValueError:
        top_k = 9
    top_k = max(1, min(top_k, 20))

    image_min_score_input = str(values.get("image_min_score", "")).strip()
    image_min_score = None
    if image_min_score_input:
        try:
            parsed_min_score = float(image_min_score_input)
        except ValueError:
            image_min_score = None
        else:
            image_min_score = max(0.0, min(parsed_min_score, 1.0))

    query = str(values.get("query", "")).strip()
    reference_card_id = str(values.get("reference_card_id", "")).strip()
    search_mode = _infer_art_search_mode(
        values.get("search_mode"),
        query=query,
        reference_card_id=reference_card_id,
        has_upload=has_upload,
    )
    if has_upload or search_mode == "upload":
        query = ""

    return ArtSearchControls(
        search_mode=search_mode,
        query=query,
        reference_card_id=reference_card_id,
        set_codes_input=str(values.get("set_codes", "")).strip(),
        top_k=top_k,
        image_min_score=image_min_score,
        image_min_score_input=image_min_score_input,
        show_match_details=_coerce_query_flag(values.get("show_match_details")),
    )


def _parse_art_controls(request: Request) -> ArtSearchControls:
    """Parse request query parameters into typed art-search controls."""

    return _parse_art_controls_from_mapping(request.query_params)


def _filter_matches(matches: list[CardMatch], *, has_image_only: bool) -> list[CardMatch]:
    """Apply lightweight web-layer filters.

    ``has_image_only`` means the card must have a usable local cached image file for
    the current web app, not merely that upstream image metadata exists.
    """

    if not has_image_only or not matches:
        return matches

    image_urls = _match_image_urls(matches)
    return [match for match in matches if match.card.scryfall_id in image_urls]


def _search_page_url(controls: SearchControls, *, page: int) -> str:
    """Build one search-page URL that preserves the current controls."""

    params: dict[str, str] = {
        "query_mode": controls.query_mode,
        "query": controls.query,
        "set_codes": controls.set_codes_input,
        "top_k": str(controls.top_k),
    }
    if page > 1:
        params["page"] = str(page)
    if controls.has_image_only:
        params["has_image_only"] = "1"
    if controls.show_explanations:
        params["show_explanations"] = "1"
    if controls.fuzzy_name:
        params["fuzzy_name"] = "1"
    if controls.normalize_mtg_lingo and controls.query_mode == "semantic":
        params["normalize_mtg_lingo"] = "1"
    if controls.semantic_min_score_input:
        params["semantic_min_score"] = controls.semantic_min_score_input
    return "/search?" + urlencode(params)


def _search_results(controls: SearchControls) -> tuple[list[CardMatch], str | None, bool]:
    """Run the requested search workflow and return one page of matches."""

    has_name_query = bool(controls.name)
    has_oracle_query = bool(controls.oracle)
    has_semantic_query = bool(controls.semantic)
    set_codes = _parse_set_codes(controls.set_codes_input)

    active_searches = [has_name_query, has_oracle_query, has_semantic_query]
    if sum(active_searches) > 1:
        return [], (
            "Use either card name, Rules text, or Concept search in one search, "
            "not more than one at once."
        ), False

    if not has_name_query and not has_oracle_query and not has_semantic_query:
        return [], None, False

    fetch_limit = min(200, max((controls.top_k * controls.page) + 1, controls.top_k * 4))

    if has_semantic_query:
        state = read_text_index_state()
        if state is None or state.get("status") != "fresh":
            return [], (
                "Concept search is not ready yet. Run "
                f"`{semantic_index_command()}` first, or use "
                f"`{semantic_index_command(force=True)}` for a full rebuild."
            ), False
        semantic_kwargs: dict[str, Any] = dict(
            semantic=controls.semantic,
            top_k=fetch_limit,
            set_codes=set_codes,
        )
        if controls.has_image_only:
            semantic_kwargs["has_image"] = True
        if controls.normalize_mtg_lingo:
            semantic_kwargs["normalize_mtg_lingo"] = True
        if controls.semantic_min_score is not None:
            semantic_kwargs["min_score"] = controls.semantic_min_score
        all_matches = find_cards(**semantic_kwargs)
    elif has_oracle_query:
        oracle_kwargs: dict[str, Any] = dict(
            oracle=controls.oracle,
            top_k=fetch_limit,
            set_codes=set_codes,
        )
        if controls.has_image_only:
            oracle_kwargs["has_image"] = True
        all_matches = find_cards(**oracle_kwargs)
    else:
        name_kwargs: dict[str, Any] = dict(
            name=controls.name,
            top_k=fetch_limit,
            set_codes=set_codes,
        )
        if controls.has_image_only:
            name_kwargs["has_image"] = True
        all_matches = find_cards(**name_kwargs)
    matches = _filter_matches(all_matches, has_image_only=controls.has_image_only)
    start_index = (controls.page - 1) * controls.top_k
    end_index = start_index + controls.top_k
    has_next_page = len(matches) > end_index
    matches = matches[start_index:end_index]
    if matches:
        return matches, None, has_next_page

    if has_name_query and controls.fuzzy_name:
        fuzzy_card = find_card_by_name(controls.name, fuzzy=True)
        if fuzzy_card is not None and (
            not controls.has_image_only or _card_image_url(fuzzy_card) is not None
        ):
            return [
                CardMatch(
                    card=fuzzy_card,
                    score=0.75,
                    mode="name_fuzzy",
                    explanation="Fuzzy fallback recovered the closest card name.",
                )
            ], "No direct name match; showing the closest fuzzy match.", False

    return [], "No matching cards found in the local database.", False


def _build_example_call(controls: SearchControls) -> str:
    """Render a small Python-call preview that mirrors the current UI settings."""

    notes: list[str] = []

    if controls.semantic:
        call_parts = [f'semantic="{controls.semantic}"']
    elif controls.oracle:
        call_parts = [f'oracle="{controls.oracle}"']
    elif controls.name:
        call_parts = [f'name="{controls.name}"']
    elif controls.query_mode == "oracle":
        call_parts = ['oracle="destroy target creature"']
    elif controls.query_mode == "semantic":
        call_parts = ['semantic="kill any monster"']
    else:
        call_parts = ['name="Lightning Bolt"']
    call_parts.append(f"top_k={controls.top_k}")
    set_codes = _parse_set_codes(controls.set_codes_input)
    if set_codes:
        call_parts.append(f"set_codes={set_codes!r}")
    if controls.semantic is not None and controls.semantic_min_score is not None:
        call_parts.append(f"min_score={controls.semantic_min_score:.2f}")
    if controls.semantic and controls.query_mode == "semantic" and controls.normalize_mtg_lingo:
        call_parts.append("normalize_mtg_lingo=True")
    if controls.has_image_only:
        call_parts.append("has_image=True")
    if controls.fuzzy_name and controls.query_mode == "name" and controls.name:
        notes.append("web fallback: fuzzy_name=True")
    preview = "find_cards(" + ", ".join(call_parts) + ")"
    if notes:
        preview += "  # " + "; ".join(notes)
    return preview


def _build_query_interpretation(controls: SearchControls) -> dict[str, Any] | None:
    """Build a small semantic-query interpretation payload for the template."""

    if controls.query_mode != "semantic" or not controls.semantic:
        return None

    interpretation: dict[str, Any] = {
        "original_query": controls.semantic,
        "concept_query_used": controls.semantic,
        "normalized_query": controls.semantic,
        "mtg_slang_enabled": controls.normalize_mtg_lingo,
        "detected_labels": [],
        "debug_notes": [],
        "status_note": "MTG slang interpretation is off.",
    }
    if not controls.normalize_mtg_lingo:
        return interpretation

    normalized = normalize_mtg_query(controls.semantic)
    label_lookup = {
        entry.concept_id: entry.canonical_label for entry in get_mtg_lingo_entries()
    }
    detected_labels = [
        label_lookup.get(concept_id, concept_id.replace("_", " "))
        for concept_id in normalized.detected_concepts
    ]
    interpretation.update(
        {
            "concept_query_used": normalized.semantic_query or controls.semantic,
            "normalized_query": normalized.normalized_query or controls.semantic,
            "detected_labels": detected_labels,
            "debug_notes": normalized.debug_notes,
            "status_note": (
                "No MTG slang normalization applied."
                if not detected_labels
                else "MTG slang normalization applied."
            ),
        }
    )
    return interpretation


def _build_art_example_call(controls: ArtSearchControls) -> str:
    """Render a small Python-call preview for the art concept search page."""

    if controls.search_mode == "upload":
        call_parts = ['query_image_path="uploaded_reference_image"', f"top_k={controls.top_k}"]
        set_codes = _effective_art_set_codes(controls)
        if set_codes:
            call_parts.append(f"set_codes={set_codes!r}")
        if controls.image_min_score is not None:
            call_parts.append(f"min_score={controls.image_min_score:.2f}")
        return "find_cards_by_similar_image(" + ", ".join(call_parts) + ")"

    if controls.reference_card_id and not controls.query:
        call_parts = [
            f'card_id="{controls.reference_card_id}"',
            f"top_k={controls.top_k}",
        ]
        set_codes = _effective_art_set_codes(controls)
        if set_codes:
            call_parts.append(f"set_codes={set_codes!r}")
        if controls.image_min_score is not None:
            call_parts.append(f"min_score={controls.image_min_score:.2f}")
        return "find_similar_card_art(" + ", ".join(call_parts) + ")"

    query = controls.query or "cat in the art"
    call_parts = [f'query="{query}"', f"top_k={controls.top_k}"]
    set_codes = _effective_art_set_codes(controls)
    if set_codes:
        call_parts.append(f"set_codes={set_codes!r}")
    if controls.image_min_score is not None:
        call_parts.append(f"min_score={controls.image_min_score:.2f}")
    return "find_cards_by_image_query(" + ", ".join(call_parts) + ")"


def _local_image_url(local_path: str | None) -> str | None:
    """Translate a cached absolute image path into a web URL under ``/cached-images``."""

    if not local_path:
        return None
    legacy_local_path = Path(local_path)
    clean_local_path = Path(local_path.split("?", 1)[0])
    if (
        legacy_local_path != clean_local_path
        and legacy_local_path.exists()
        and not clean_local_path.exists()
    ):
        clean_local_path.parent.mkdir(parents=True, exist_ok=True)
        legacy_local_path.rename(clean_local_path)
    settings = get_settings()
    try:
        relative_path = clean_local_path.resolve().relative_to(settings.images_dir.resolve())
    except ValueError:
        return None
    return "/cached-images/" + relative_path.as_posix()


def _match_image_urls(
    matches: list[CardMatch],
    *,
    preferred_versions: tuple[str, ...] = ("normal", "art_crop"),
) -> dict[str, str]:
    """Return cached-image URLs for the current result set when available."""

    if not matches:
        return {}
    settings = get_settings()
    store = SQLiteStore(settings.database_path)
    local_paths = store.fetch_preferred_image_paths(
        [match.card.scryfall_id for match in matches],
        preferred_versions=preferred_versions,
    )
    return {
        card_id: image_url
        for card_id, local_path in local_paths.items()
        if (image_url := _local_image_url(local_path)) is not None
    }


def _similar_art_search_url(
    card: CardRecord,
    *,
    set_codes_input: str | None = None,
) -> str:
    """Build a deep link into scoped image-to-image search for one card."""

    set_codes = _parse_set_codes(set_codes_input or "")
    if not set_codes:
        set_codes = list(get_settings().default_image_sets)
    if not set_codes and card.set_code:
        set_codes = [card.set_code.lower()]
    params = {"reference_card_id": card.scryfall_id}
    if set_codes:
        params["set_codes"] = ",".join(code.upper() for code in set_codes)
    return "/art-search?" + urlencode(params)


def _similar_art_search_urls(
    matches: list[CardMatch],
    *,
    set_codes_input: str | None = None,
) -> dict[str, str]:
    """Return deep links for cards that already have cached art-crop images."""

    if not matches:
        return {}
    settings = get_settings()
    store = SQLiteStore(settings.database_path)
    local_paths = store.fetch_preferred_image_paths(
        [match.card.scryfall_id for match in matches],
        preferred_versions=("art_crop",),
    )
    urls: dict[str, str] = {}
    for match in matches:
        if local_paths.get(match.card.scryfall_id):
            urls[match.card.scryfall_id] = _similar_art_search_url(
                match.card,
                set_codes_input=set_codes_input,
            )
    return urls


def _card_image_url(card: CardRecord) -> str | None:
    """Return one cached image URL for a single card, if one exists."""

    settings = get_settings()
    store = SQLiteStore(settings.database_path)
    local_paths = store.fetch_preferred_image_paths([card.scryfall_id])
    return _local_image_url(local_paths.get(card.scryfall_id))


def _card_similar_art_url(card: CardRecord) -> str | None:
    """Return a deep link for similar-art search when cached art is available."""

    settings = get_settings()
    store = SQLiteStore(settings.database_path)
    local_paths = store.fetch_preferred_image_paths(
        [card.scryfall_id],
        preferred_versions=("art_crop",),
    )
    if not local_paths.get(card.scryfall_id):
        return None
    return _similar_art_search_url(card, set_codes_input=card.set_code or "")


def _uploaded_image_to_data_url(content: bytes, content_type: str | None) -> str:
    """Return a browser-safe data URL for an uploaded reference image preview."""

    mime_type = content_type or "image/jpeg"
    encoded = base64.b64encode(content).decode("ascii")
    return f"data:{mime_type};base64,{encoded}"


def _art_reference_context(
    controls: ArtSearchControls,
    *,
    reference_card: CardRecord | None,
    uploaded_image_name: str | None,
    uploaded_image_preview_url: str | None,
) -> dict[str, Any]:
    """Build a small context block describing how art retrieval was run."""

    explicit_set_codes = _parse_set_codes(controls.set_codes_input)
    default_image_sets = list(get_settings().default_image_sets)
    set_codes = explicit_set_codes or default_image_sets
    if controls.search_mode == "upload":
        mode_label = "Uploaded image"
        summary = uploaded_image_name or "Uploaded reference image"
    elif controls.search_mode == "reference_card":
        mode_label = "Reference card"
        summary = reference_card.name if reference_card is not None else controls.reference_card_id
    else:
        mode_label = "Text prompt"
        summary = controls.query or "Art concept prompt"

    if explicit_set_codes:
        scope_label = "Override"
        scope_summary = ", ".join(code.upper() for code in explicit_set_codes)
    elif default_image_sets:
        scope_label = "Saved universe"
        scope_summary = f"{len(default_image_sets)} sets"
    else:
        scope_label = "None"
        scope_summary = "—"

    return {
        "mode_label": mode_label,
        "summary": summary,
        "set_scope_label": scope_label,
        "set_scope": scope_summary,
        "top_k": controls.top_k,
        "image_min_score": (
            f"{controls.image_min_score:.2f}"
            if controls.image_min_score is not None
            else f"{get_settings().image_score_threshold:.2f}"
        ),
        "preview_url": uploaded_image_preview_url,
        "preview_alt": uploaded_image_name or summary,
    }


def _image_index_state(
    *,
    set_codes: list[str],
    image_version: str = "art_crop",
) -> dict[str, Any]:
    """Return scoped image-index readiness for the current art-search request."""

    settings = get_settings()
    store = SQLiteStore(settings.database_path)
    runtime = get_image_embedding_runtime_status(settings=settings)
    source_stats = store.fetch_image_embedding_source_stats(
        image_version=image_version,
        set_codes=set_codes,
    )
    exact_run = store.get_latest_completed_image_index_run(
        model_name=settings.local_image_embedding_model,
        image_version=image_version,
        set_scope=set_codes,
    )
    latest_run = _resolve_covering_image_index_run(
        store,
        model_name=settings.local_image_embedding_model,
        image_version=image_version,
        set_codes=set_codes,
        source_stats=source_stats,
    )

    if latest_run is None:
        reason = "image index has not been built yet"
        if exact_run is not None:
            if int(exact_run["indexed_count"] or 0) != source_stats["cached_count"]:
                reason = "cached image count changed"
            elif (
                source_stats["latest_downloaded_at"]
                and exact_run["ended_at"]
                and source_stats["latest_downloaded_at"] > exact_run["ended_at"]
            ):
                reason = "image corpus was updated after the last image-index run"
        return {
            "status": "missing",
            "reason": reason,
            "provider": runtime["provider"],
            "model_name": runtime["model_name"],
            "model_loaded": runtime["model_loaded"],
            "loaded_at": runtime["loaded_at"],
            "image_version": image_version,
            "indexed_count": 0,
            "cached_source_images": source_stats["cached_count"],
            "updated_at": None,
            "set_scope": set_codes,
        }

    return {
        "status": "fresh",
        "reason": None,
        "provider": runtime["provider"],
        "model_name": runtime["model_name"],
        "model_loaded": runtime["model_loaded"],
        "loaded_at": runtime["loaded_at"],
        "image_version": image_version,
        "indexed_count": int(latest_run["indexed_count"] or 0),
        "cached_source_images": source_stats["cached_count"],
        "updated_at": latest_run["ended_at"],
        "set_scope": set_codes,
        "run_id": int(latest_run["id"]),
    }


def _art_search_status_message(controls: ArtSearchControls, state: dict[str, Any]) -> str:
    """Build a blocking helper message for missing or stale art-search readiness."""

    scope_label = ", ".join(code.upper() for code in _effective_art_set_codes(controls))
    setup_command = art_search_setup_command(controls.set_codes_input)
    if state.get("cached_source_images", 0) == 0:
        return (
            f"Art concept search is not ready for {scope_label}. "
            "No cached art_crop images were found in the active local image universe. "
            f"Run `{setup_command}` first."
        )
    reason = state.get("reason") or "scoped image index is not fresh"
    return (
        f"Art concept search is not ready for {scope_label}. "
        f"The local image index is {state.get('status')} ({reason}). "
        f"Run `{setup_command}` first."
    )


def _art_search_results(
    controls: ArtSearchControls,
    *,
    uploaded_image_path: str | None = None,
) -> tuple[list[CardMatch], str | None, dict[str, Any] | None]:
    """Run scoped art concept retrieval and return matches plus readiness state."""

    if controls.search_mode == "reference_card" and not controls.reference_card_id:
        return [], "Reference-card mode requires opening this page from Find similar art.", None

    if (
        controls.search_mode == "upload"
        and not uploaded_image_path
    ):
        return [], "Upload mode requires a reference image file.", None

    if not controls.query and not controls.reference_card_id and not uploaded_image_path:
        return [], None, None

    set_codes = _effective_art_set_codes(controls)
    if not set_codes:
        return (
            [],
            (
                "Art concept search requires a saved image universe or one or more "
                "set codes because the local image corpus is intentionally scoped by set."
            ),
            None,
        )

    state = _image_index_state(set_codes=set_codes, image_version="art_crop")
    if state.get("status") != "fresh":
        return [], _art_search_status_message(controls, state), state

    if controls.search_mode == "upload":
        image_query_kwargs = {
            "query_image_path": uploaded_image_path,
            "top_k": controls.top_k,
            "set_codes": set_codes,
        }
        if controls.image_min_score is not None:
            image_query_kwargs["min_score"] = controls.image_min_score
        try:
            matches = find_cards_by_similar_image(**image_query_kwargs)
        except (FileNotFoundError, ValueError) as exc:
            return [], str(exc), state
    elif controls.query:
        image_query_kwargs: dict[str, Any] = {
            "query": controls.query,
            "top_k": controls.top_k,
            "set_codes": set_codes,
        }
        if controls.image_min_score is not None:
            image_query_kwargs["min_score"] = controls.image_min_score
        matches = find_cards_by_image_query(**image_query_kwargs)
    else:
        image_query_kwargs = {
            "card_id": controls.reference_card_id,
            "top_k": controls.top_k,
            "set_codes": set_codes,
        }
        if controls.image_min_score is not None:
            image_query_kwargs["min_score"] = controls.image_min_score
        try:
            matches = find_similar_card_art(**image_query_kwargs)
        except (ValueError, FileNotFoundError) as exc:
            return [], str(exc), state
    if matches:
        return matches, None, state
    if controls.search_mode == "upload":
        return [], "No visually similar card art found for the uploaded image in the active local image universe.", state
    if controls.reference_card_id and not controls.query:
        return [], "No visually similar card art found in the active local image universe.", state
    return [], "No matching card art found in the active local image universe.", state


def _app_context(request: Request) -> dict[str, Any]:
    """Build context shared by HTML templates."""

    settings = get_settings()
    image_cache_summary = ImageCacheSummary()
    total_cards = 0
    latest_sync = None
    text_index_state = read_text_index_state(settings=settings)
    embedding_runtime = get_embedding_runtime_status()
    image_embedding_runtime = get_image_embedding_runtime_status(settings=settings)
    if settings.database_path.exists():
        store = SQLiteStore(settings.database_path)
        store.initialize()
        image_cache_summary = get_image_cache_summary(
            set_codes=list(settings.default_image_sets) or None,
            settings=settings,
        )
        total_cards = store.get_total_card_count()
        latest_sync = store.get_latest_completed_sync(settings.default_bulk_type)
    css_path = WEB_ROOT / "static" / "app.css"
    repo_url = None
    try:
        repo_url = subprocess.run(
            ["git", "-C", str(settings.project_root), "remote", "get-url", "origin"],
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()
    except Exception:
        repo_url = None
    return {
        "request": request,
        "page_title": "ScrAIFall",
        "database_exists": settings.database_path.exists(),
        "database_path": str(settings.database_path),
        "data_dir": str(settings.data_dir),
        "project_root": str(settings.project_root),
        "total_cards": total_cards,
        "latest_sync": latest_sync,
        "repo_url": repo_url,
        "text_index_state": text_index_state,
        "embedding_runtime": embedding_runtime,
        "image_embedding_runtime": image_embedding_runtime,
        "image_cache_summary": image_cache_summary,
        "default_image_sets": list(settings.default_image_sets),
        "default_image_sets_input": _default_image_sets_input(settings),
        "default_embedding_model": DEFAULT_LOCAL_EMBEDDING_MODEL,
        "default_semantic_score_threshold": settings.semantic_score_threshold,
        "default_image_score_threshold": settings.image_score_threshold,
        "app_css_version": int(css_path.stat().st_mtime),
    }


def _render_template(request: Request, name: str, context: dict[str, Any], status_code: int = 200):
    """Render a Jinja template with shared base context."""

    template_context = _app_context(request)
    template_context.update(context)
    return TEMPLATES.TemplateResponse(
        request=request,
        name=name,
        context=template_context,
        status_code=status_code,
    )


def _fetch_card_record(card_id: str) -> CardRecord | None:
    """Fetch one card from the local SQLite database by its Scryfall ID."""

    settings = get_settings()
    store = SQLiteStore(settings.database_path)
    return store.fetch_card_by_id(card_id)


def _render_art_search_page(
    request: Request,
    controls: ArtSearchControls,
    *,
    uploaded_image_name: str | None = None,
    uploaded_image_preview_url: str | None = None,
    uploaded_image_path: str | None = None,
) -> HTMLResponse:
    """Render the art-search page for text, reference-card, or upload modes."""

    settings = get_settings()
    matches: list[CardMatch] = []
    status_message: str | None = None
    art_display_image_urls: dict[str, str] = {}
    art_hover_image_urls: dict[str, str] = {}
    similar_art_search_urls: dict[str, str] = {}
    image_index_state: dict[str, Any] | None = None
    scoped_image_cache_summary = ImageCacheSummary()
    reference_card = None
    has_query = bool(
        controls.search_mode in {"reference_card", "upload"}
        or controls.query
        or controls.reference_card_id
        or uploaded_image_path
    )
    set_codes = _effective_art_set_codes(controls)

    if settings.database_path.exists():
        scoped_image_cache_summary = get_image_cache_summary(
            set_codes=set_codes,
            settings=settings,
        )
        if controls.reference_card_id:
            reference_card = _fetch_card_record(controls.reference_card_id)

    if settings.database_path.exists() and has_query:
        matches, status_message, image_index_state = _art_search_results(
            controls,
            uploaded_image_path=uploaded_image_path,
        )
        art_display_image_urls = _match_image_urls(
            matches,
            preferred_versions=("normal", "art_crop"),
        )
        art_hover_image_urls = _match_image_urls(
            matches,
            preferred_versions=("art_crop", "normal"),
        )
        similar_art_search_urls = _similar_art_search_urls(
            matches,
            set_codes_input=controls.set_codes_input,
        )
    elif has_query:
        status_message = "Local database not found yet. Run sync_bulk_data() first."

    if image_index_state is None and set_codes:
        image_index_state = _image_index_state(set_codes=set_codes, image_version="art_crop")

    return _render_template(
        request,
        "art_search.html",
        {
            "controls": controls,
            "matches": matches,
            "art_display_image_urls": art_display_image_urls,
            "art_hover_image_urls": art_hover_image_urls,
            "similar_art_search_urls": similar_art_search_urls,
            "status_message": status_message,
            "result_count": len(matches),
            "example_call": _build_art_example_call(controls),
            "page_title": "Art concept search · ScrAIFall",
            "image_cache_summary": scoped_image_cache_summary,
            "image_index_state": image_index_state,
            "reference_card": reference_card,
            "reference_context": _art_reference_context(
                controls,
                reference_card=reference_card,
                uploaded_image_name=uploaded_image_name,
                uploaded_image_preview_url=uploaded_image_preview_url,
            ),
            "uploaded_image_preview_url": uploaded_image_preview_url,
            "uploaded_image_name": uploaded_image_name,
        },
    )


def create_app() -> FastAPI:
    """Create and configure the FastAPI app for the server-rendered UI."""

    settings = get_settings()
    settings.ensure_directories()

    app = FastAPI(
        title="ScrAIFall",
        summary="Local MTG card intelligence web UI backed by mtg_card_intel",
        version="0.1.0",
    )
    app.mount("/static", StaticFiles(directory=str(WEB_ROOT / "static")), name="static")
    app.mount(
        "/cached-images",
        StaticFiles(directory=str(settings.images_dir)),
        name="cached_images",
    )

    @app.get("/", response_class=HTMLResponse)
    def homepage(request: Request) -> HTMLResponse:
        """Render the landing page for the search UI."""

        return _render_template(request, "home.html", {})

    @app.get("/search", response_class=HTMLResponse)
    def search_page(request: Request) -> HTMLResponse:
        """Render the dedicated search results page for local card lookup."""

        controls = _parse_controls(request)
        matches: list[CardMatch] = []
        status_message: str | None = None
        has_next_page = False
        card_image_urls: dict[str, str] = {}
        query_interpretation = _build_query_interpretation(controls)
        has_query = bool(controls.name or controls.oracle or controls.semantic)
        if settings.database_path.exists() and has_query:
            matches, status_message, has_next_page = _search_results(controls)
            card_image_urls = _match_image_urls(matches)
        elif has_query:
            status_message = "Local database not found yet. Run sync_bulk_data() first."

        return _render_template(
            request,
            "search.html",
            {
                "controls": controls,
                "matches": matches,
                "card_image_urls": card_image_urls,
                "similar_art_search_urls": _similar_art_search_urls(
                    matches,
                    set_codes_input=controls.set_codes_input,
                ),
                "status_message": status_message,
                "result_count": len(matches),
                "current_page": controls.page,
                "has_prev_page": controls.page > 1,
                "has_next_page": has_next_page,
                "prev_page_url": _search_page_url(controls, page=controls.page - 1)
                if controls.page > 1
                else None,
                "next_page_url": _search_page_url(controls, page=controls.page + 1)
                if has_next_page
                else None,
                "example_call": _build_example_call(controls),
                "query_interpretation": query_interpretation,
            },
        )

    @app.get("/art-search", response_class=HTMLResponse)
    def art_search_page(request: Request) -> HTMLResponse:
        """Render the dedicated art concept search page for cached local images."""

        controls = _parse_art_controls(request)
        return _render_art_search_page(request, controls)

    @app.post("/art-search", response_class=HTMLResponse)
    async def art_search_upload_page(request: Request) -> HTMLResponse:
        """Handle uploaded-image art search without persisting user files."""

        content_type = request.headers.get("content-type", "")
        body = await request.body()
        form, uploaded_file = _parse_art_post_body(content_type, body)
        has_upload = bool(
            uploaded_file is not None
            and uploaded_file.get("filename")
            and str(uploaded_file["filename"]).strip()
        )
        controls = _parse_art_controls_from_mapping(form, has_upload=has_upload)

        if controls.search_mode != "upload":
            return _render_art_search_page(request, controls)

        if not has_upload:
            return _render_art_search_page(request, controls)

        if uploaded_file["content_type"] and not str(uploaded_file["content_type"]).startswith("image/"):
            return _render_art_search_page(
                request,
                controls,
                uploaded_image_name=uploaded_file["filename"],
            )

        content = uploaded_file["content"]
        if not content:
            return _render_art_search_page(
                request,
                controls,
                uploaded_image_name=uploaded_file["filename"],
            )

        suffix = Path(uploaded_file["filename"] or "reference-image").suffix or ".jpg"
        with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as handle:
            handle.write(content)
            temp_path = handle.name
        try:
            return _render_art_search_page(
                request,
                controls,
                uploaded_image_name=uploaded_file["filename"],
                uploaded_image_preview_url=_uploaded_image_to_data_url(
                    content,
                    uploaded_file["content_type"],
                ),
                uploaded_image_path=temp_path,
            )
        finally:
            Path(temp_path).unlink(missing_ok=True)

    @app.get("/cards/{card_id}", response_class=HTMLResponse)
    def card_detail(request: Request, card_id: str) -> HTMLResponse:
        """Render the first card detail page using the local SQLite record."""

        card = _fetch_card_record(card_id)
        if card is None:
            return _render_template(
                request,
                "card_not_found.html",
                {"missing_card_id": card_id, "page_title": "Card not found"},
                status_code=404,
            )
        return _render_template(
            request,
            "card_detail.html",
            {
                "card": card,
                "card_image_url": _card_image_url(card),
                "similar_art_search_url": _card_similar_art_url(card),
                "page_title": card.name,
            },
        )

    @app.get("/health")
    def health() -> dict[str, Any]:
        """Return a lightweight JSON health payload for local verification."""

        settings = get_settings()
        return {
            "status": "ok",
            "app": "scraifall",
            "database_exists": settings.database_path.exists(),
            "database_path": str(settings.database_path),
            "data_dir": str(settings.data_dir),
        }

    return app


app = create_app()
