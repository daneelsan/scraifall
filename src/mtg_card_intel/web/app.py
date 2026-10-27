"""FastAPI application factory and routes for the Scraifall web UI."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from ..config import get_settings
from ..ingest import get_image_cache_summary
from ..retrieval import find_card_by_name, find_cards
from ..storage import SQLiteStore
from ..types import CardMatch, CardRecord, ImageCacheSummary

WEB_ROOT = Path(__file__).resolve().parent
TEMPLATES = Jinja2Templates(directory=str(WEB_ROOT / "templates"))


@dataclass(slots=True)
class SearchControls:
    """Homepage controls that let users tune the local search behavior."""

    name: str = ""
    oracle: str = ""
    set_codes_input: str = ""
    top_k: int = 5
    fuzzy_name: bool = False
    has_image_only: bool = False
    show_explanations: bool = False


def _query_flag(request: Request, key: str) -> bool:
    """Return ``True`` when a checkbox-style query parameter is enabled."""

    value = request.query_params.get(key)
    if value is None:
        return False
    return value.lower() not in {"0", "false", "off", "no", ""}


def _parse_set_codes(raw_value: str) -> list[str]:
    """Parse a comma-delimited list of set codes from the web search form."""

    return [item.strip().lower() for item in raw_value.split(",") if item.strip()]


def _parse_controls(request: Request) -> SearchControls:
    """Parse request query parameters into a typed search-controls object."""

    raw_top_k = request.query_params.get("top_k", "5")
    try:
        top_k = int(raw_top_k)
    except ValueError:
        top_k = 5
    top_k = max(1, min(top_k, 20))
    return SearchControls(
        name=request.query_params.get("name", "").strip(),
        oracle=request.query_params.get("oracle", "").strip(),
        set_codes_input=request.query_params.get("set_codes", "").strip(),
        top_k=top_k,
        fuzzy_name=_query_flag(request, "fuzzy_name"),
        has_image_only=_query_flag(request, "has_image_only"),
        show_explanations=_query_flag(request, "show_explanations"),
    )


def _filter_matches(matches: list[CardMatch], *, has_image_only: bool) -> list[CardMatch]:
    """Apply lightweight web-layer filters that already exist in card metadata."""

    if not has_image_only:
        return matches
    return [match for match in matches if match.card.has_image]


def _search_results(controls: SearchControls) -> tuple[list[CardMatch], str | None]:
    """Run the requested search workflow and return matches plus an optional note."""

    has_name_query = bool(controls.name)
    has_oracle_query = bool(controls.oracle)
    set_codes = _parse_set_codes(controls.set_codes_input)

    if has_name_query and has_oracle_query:
        return [], "Use either card name or Oracle text in one search, not both at once."

    if not has_name_query and not has_oracle_query:
        return [], None

    if has_oracle_query:
        matches = find_cards(oracle=controls.oracle, top_k=controls.top_k, set_codes=set_codes)
    else:
        matches = find_cards(name=controls.name, top_k=controls.top_k, set_codes=set_codes)
    matches = _filter_matches(matches, has_image_only=controls.has_image_only)
    if matches:
        return matches, None

    if has_name_query and controls.fuzzy_name:
        fuzzy_card = find_card_by_name(controls.name, fuzzy=True)
        if fuzzy_card is not None and (not controls.has_image_only or fuzzy_card.has_image):
            return [
                CardMatch(
                    card=fuzzy_card,
                    score=0.75,
                    mode="name_fuzzy",
                    explanation="Fuzzy fallback recovered the closest card name.",
                )
            ], "No direct name match; showing the closest fuzzy match."

    return [], "No matching cards found in the local database."


def _build_example_call(controls: SearchControls) -> str:
    """Render a small Python-call preview that mirrors the current UI settings."""

    if controls.oracle:
        call_parts = [f'oracle="{controls.oracle}"']
    elif controls.name:
        call_parts = [f'name="{controls.name}"']
    else:
        call_parts = ['name="Lightning Bolt"']
    call_parts.append(f"top_k={controls.top_k}")
    set_codes = _parse_set_codes(controls.set_codes_input)
    if set_codes:
        call_parts.append(f"set_codes={set_codes!r}")
    if controls.has_image_only:
        call_parts.append("has_image=True")
    if controls.fuzzy_name and controls.name and not controls.oracle:
        call_parts.append("# web fallback: fuzzy_name=True")
    return "find_cards(" + ", ".join(call_parts) + ")"


def _local_image_url(local_path: str | None) -> str | None:
    """Translate a cached absolute image path into a web URL under ``/cached-images``."""

    if not local_path:
        return None
    legacy_local_path = Path(local_path)
    clean_local_path = Path(local_path.split("?", 1)[0])
    if legacy_local_path != clean_local_path and legacy_local_path.exists() and not clean_local_path.exists():
        clean_local_path.parent.mkdir(parents=True, exist_ok=True)
        legacy_local_path.rename(clean_local_path)
    settings = get_settings()
    try:
        relative_path = clean_local_path.resolve().relative_to(settings.images_dir.resolve())
    except ValueError:
        return None
    return "/cached-images/" + relative_path.as_posix()


def _match_image_urls(matches: list[CardMatch]) -> dict[str, str]:
    """Return cached-image URLs for the current result set when available."""

    if not matches:
        return {}
    settings = get_settings()
    store = SQLiteStore(settings.database_path)
    local_paths = store.fetch_preferred_image_paths([match.card.scryfall_id for match in matches])
    return {
        card_id: image_url
        for card_id, local_path in local_paths.items()
        if (image_url := _local_image_url(local_path)) is not None
    }


def _card_image_url(card: CardRecord) -> str | None:
    """Return one cached image URL for a single card, if one exists."""

    settings = get_settings()
    store = SQLiteStore(settings.database_path)
    local_paths = store.fetch_preferred_image_paths([card.scryfall_id])
    return _local_image_url(local_paths.get(card.scryfall_id))


def _app_context(request: Request) -> dict[str, Any]:
    """Build context shared by HTML templates."""

    settings = get_settings()
    image_cache_summary = ImageCacheSummary()
    if settings.database_path.exists():
        image_cache_summary = get_image_cache_summary(settings=settings)
    return {
        "request": request,
        "page_title": "ScrAIFall",
        "database_exists": settings.database_path.exists(),
        "database_path": str(settings.database_path),
        "data_dir": str(settings.data_dir),
        "image_cache_summary": image_cache_summary,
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

        controls = _parse_controls(request)
        return _render_template(
            request,
            "home.html",
            {
                "controls": controls,
                "example_call": _build_example_call(controls),
            },
        )

    @app.get("/search", response_class=HTMLResponse)
    def search_page(request: Request) -> HTMLResponse:
        """Render the dedicated search results page for local card lookup."""

        controls = _parse_controls(request)
        matches: list[CardMatch] = []
        status_message: str | None = None
        card_image_urls: dict[str, str] = {}
        has_query = bool(controls.name or controls.oracle)
        if settings.database_path.exists() and has_query:
            matches, status_message = _search_results(controls)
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
                "status_message": status_message,
                "result_count": len(matches),
                "example_call": _build_example_call(controls),
            },
        )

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
