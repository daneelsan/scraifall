"""Command-line interface for common local ScrAIFall workflows."""

from __future__ import annotations

import argparse
import json
from typing import Sequence

from .config import get_settings, persist_default_image_sets
from .embeddings import get_embedding_runtime_status, get_image_embedding_runtime_status
from .index_state import read_text_index_state
from .ingest import (
    DEFAULT_IMAGE_CACHE_COMMIT_BATCH_SIZE,
    DEFAULT_IMAGE_CACHE_WORKERS,
    cache_image_corpus,
    cache_images,
    get_image_cache_summary,
    sync_bulk_data,
)
from .retrieval import (
    _resolve_covering_image_index_run,
    build_image_index,
    build_text_index,
    ensure_image_index,
    ensure_text_index,
)
from .storage import SQLiteStore


def _parse_sets(raw_value: str | None) -> list[str]:
    """Split a comma-delimited set list into normalized lowercase codes."""

    if not raw_value:
        return []
    return [item.strip().lower() for item in raw_value.split(",") if item.strip()]


def _format_set_scope(set_codes: list[str]) -> str:
    """Render a human-friendly image-universe label for CLI output."""

    if not set_codes:
        return "all cached sets"
    return ",".join(code.upper() for code in set_codes)


def _format_default_universe(set_codes: list[str]) -> str:
    """Render the saved default image universe for status output."""

    if not set_codes:
        return "not set"
    return f"{len(set_codes)} sets ({_format_set_scope(set_codes)})"


def _verbosity(args: argparse.Namespace) -> bool:
    """Return whether command progress logging should be enabled."""

    return not getattr(args, "quiet", False)


def _print_sync_summary(report) -> None:
    """Print a compact sync result line."""

    print(
        f"[scraifall] Sync complete: status={report.status}, rows={report.row_count}, "
        f"downloaded={report.downloaded}, rebuilt_database={report.rebuilt_database}"
    )


def _print_text_index_summary(report, *, action: str) -> None:
    """Print a compact text-index result line."""

    print(
        f"[scraifall] Text index {action}: collection={report.collection_name}, "
        f"provider={report.provider}, indexed_count={report.indexed_count}, rebuilt={report.rebuilt}"
    )


def _print_image_cache_status(set_codes: list[str]) -> None:
    """Print a compact image-corpus coverage summary for the selected scope."""

    summary = get_image_cache_summary(set_codes=set_codes)
    universe = _format_set_scope(summary.set_codes or set_codes)
    print(
        f"[scraifall] Image corpus status: universe={universe}, total_cards={summary.total_cards}, "
        f"cached_normal={summary.cached_cards_by_version.get('normal', 0)}, "
        f"cached_art_crop={summary.cached_cards_by_version.get('art_crop', 0)}"
    )


def _print_image_index_status(*, image_version: str, set_codes: list[str]) -> None:
    """Print the latest image-index state for the selected model and scope."""

    settings = get_settings()
    store = SQLiteStore(settings.database_path)
    store.initialize()
    payload = _image_index_status_payload(store, image_version=image_version, set_codes=set_codes)
    universe = _format_set_scope(set_codes)
    if payload["status"] != "fresh":
        print(
            f"[scraifall] Image index status: universe={universe}, version={image_version}, "
            f"model={settings.local_image_embedding_model}, indexed_count={payload['indexed_count']}, "
            f"cached_source_images={payload['cached_source_images']}, status={payload['status']}, "
            f"reason={payload['reason']}"
        )
        return

    print(
        f"[scraifall] Image index status: universe={universe}, version={image_version}, "
        f"model={settings.local_image_embedding_model}, indexed_count={payload['indexed_count']}, "
        f"cached_source_images={payload['cached_source_images']}, last_completed={payload['updated_at']}"
    )


def _text_index_status_payload(store: SQLiteStore) -> dict:
    """Build a machine-readable view of the semantic text-index state."""

    settings = get_settings()
    text_runtime = get_embedding_runtime_status()
    text_state = read_text_index_state(settings=settings)
    latest_sync = store.get_latest_completed_sync(settings.default_bulk_type)

    if text_state is None:
        return {
            "status": "missing",
            "reason": "text index state file is missing",
            "collection_name": settings.text_collection_name,
            "provider": text_runtime["provider"],
            "indexed_count": 0,
            "updated_at": None,
        }

    reason = None
    if text_state.get("status") != "fresh":
        reason = text_state.get("reason") or f"text index state is {text_state.get('status')}"
    elif latest_sync is not None and text_state.get("source_run_id") != int(latest_sync["id"]):
        reason = "text index was built from an older sync run"
    elif latest_sync is not None and text_state.get("bulk_updated_at") != latest_sync["updated_at"]:
        reason = "text index bulk timestamp does not match the latest sync"

    return {
        "status": text_state.get("status"),
        "reason": reason,
        "collection_name": text_state.get("collection_name") or settings.text_collection_name,
        "provider": text_state.get("provider") or text_runtime["provider"],
        "indexed_count": int(text_state.get("indexed_count") or 0),
        "updated_at": text_state.get("updated_at"),
        "source_run_id": text_state.get("source_run_id"),
        "bulk_updated_at": text_state.get("bulk_updated_at"),
    }


def _image_cache_status_payload(store: SQLiteStore, *, set_codes: list[str]) -> dict:
    """Build a machine-readable view of scoped image-corpus coverage."""

    summary = get_image_cache_summary(set_codes=set_codes)
    latest_run = store.get_latest_completed_image_cache_run(set_scope=set_codes)
    payload = {
        "set_scope": summary.set_codes or set_codes,
        "total_cards": summary.total_cards,
        "cached_cards_by_version": summary.cached_cards_by_version,
        "latest_run": None,
    }
    if latest_run is not None:
        payload["latest_run"] = {
            "id": int(latest_run["id"]),
            "image_versions": json.loads(latest_run["image_versions"]),
            "set_scope": json.loads(latest_run["set_scope"]),
            "requested_count": int(latest_run["requested_count"] or 0),
            "downloaded_count": int(latest_run["downloaded_count"] or 0),
            "skipped_count": int(latest_run["skipped_count"] or 0),
            "failed_count": int(latest_run["failed_count"] or 0),
            "started_at": latest_run["started_at"],
            "ended_at": latest_run["ended_at"],
            "status": latest_run["status"],
            "message": latest_run["message"],
        }
    return payload


def _image_index_status_payload(store: SQLiteStore, *, image_version: str, set_codes: list[str]) -> dict:
    """Build a machine-readable view of the scoped image-index state."""

    settings = get_settings()
    runtime = get_image_embedding_runtime_status(settings=settings)
    exact_run = store.get_latest_completed_image_index_run(
        model_name=settings.local_image_embedding_model,
        image_version=image_version,
        set_scope=set_codes,
    )
    source_stats = store.fetch_image_embedding_source_stats(
        image_version=image_version,
        set_codes=set_codes,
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
        status = "missing"
        indexed_count = 0
        updated_at = None
        failed_count = 0
        if exact_run is not None:
            indexed_count = int(exact_run["indexed_count"] or 0)
            updated_at = exact_run["ended_at"]
            failed_count = int(exact_run["failed_count"] or 0)
            if failed_count > 0 and indexed_count + failed_count == source_stats["cached_count"]:
                status = "partial"
                reason = exact_run["message"] or f"{failed_count} cached file(s) failed during embedding"
            if int(exact_run["indexed_count"] or 0) != source_stats["cached_count"]:
                if status != "partial":
                    reason = "cached image count changed"
            elif (
                source_stats["latest_downloaded_at"]
                and exact_run["ended_at"]
                and source_stats["latest_downloaded_at"] > exact_run["ended_at"]
            ):
                if status != "partial":
                    reason = "image corpus was updated after the last image-index run"
        return {
            "status": status,
            "reason": reason,
            "collection_name": settings.art_collection_name,
            "provider": runtime["provider"],
            "model_name": runtime["model_name"],
            "image_version": image_version,
            "indexed_count": indexed_count,
            "cached_source_images": source_stats["cached_count"],
            "updated_at": updated_at,
            "set_scope": set_codes,
            "failed_to_index_count": failed_count,
        }
    return {
        "status": "fresh",
        "reason": None,
        "collection_name": settings.art_collection_name,
        "provider": runtime["provider"],
        "model_name": runtime["model_name"],
        "image_version": image_version,
        "indexed_count": int(latest_run["indexed_count"] or 0),
        "cached_source_images": source_stats["cached_count"],
        "updated_at": latest_run["ended_at"],
        "set_scope": set_codes,
        "run_id": int(latest_run["id"]),
        "failed_to_index_count": int(latest_run["failed_count"] or 0),
    }


def _status_payload(*, set_codes: list[str], image_version: str) -> dict:
    """Build the full status payload used by text and JSON output."""

    settings = get_settings()
    store = SQLiteStore(settings.database_path)
    store.initialize()
    latest_sync = store.get_latest_completed_sync(settings.default_bulk_type)
    payload = {
        "project_root": str(settings.project_root),
        "default_image_sets": list(settings.default_image_sets),
        "default_image_universe": {
            "count": len(settings.default_image_sets),
            "set_codes": list(settings.default_image_sets),
        },
        "database": {
            "path": str(settings.database_path),
            "exists": settings.database_path.exists(),
            "total_cards": store.get_total_card_count(),
        },
        "latest_sync": None,
        "text_index": _text_index_status_payload(store),
        "text_embedding_runtime": get_embedding_runtime_status(),
        "image_corpus": _image_cache_status_payload(store, set_codes=set_codes),
        "image_index": _image_index_status_payload(
            store,
            image_version=image_version,
            set_codes=set_codes,
        ),
        "image_embedding_runtime": get_image_embedding_runtime_status(settings=settings),
    }
    if latest_sync is not None:
        payload["latest_sync"] = {
            "id": int(latest_sync["id"]),
            "bulk_type": latest_sync["bulk_type"],
            "download_uri": latest_sync["download_uri"],
            "updated_at": latest_sync["updated_at"],
            "local_path": latest_sync["local_path"],
            "row_count": int(latest_sync["row_count"] or 0),
            "started_at": latest_sync["started_at"],
            "ended_at": latest_sync["ended_at"],
            "status": latest_sync["status"],
            "message": latest_sync["message"],
        }
    return payload


def _print_status(*, set_codes: list[str], image_version: str) -> None:
    """Print a concise overview of local database and index state."""
    payload = _status_payload(set_codes=set_codes, image_version=image_version)
    print(f"[scraifall] Project root: {payload['project_root']}")
    print(
        "[scraifall] Default image universe: "
        f"{_format_default_universe(payload['default_image_sets'])}"
    )
    print(
        f"[scraifall] SQLite: path={payload['database']['path']}, exists={payload['database']['exists']}, "
        f"total_cards={payload['database']['total_cards']}"
    )
    if payload["latest_sync"] is None:
        print("[scraifall] Latest sync: missing")
    else:
        print(
            f"[scraifall] Latest sync: id={payload['latest_sync']['id']}, bulk_type={payload['latest_sync']['bulk_type']}, "
            f"rows={payload['latest_sync']['row_count']}, updated_at={payload['latest_sync']['updated_at']}, "
            f"ended_at={payload['latest_sync']['ended_at']}"
        )
    text_index = payload["text_index"]
    print(
        f"[scraifall] Text index state: status={text_index['status']}, collection={text_index['collection_name']}, "
        f"provider={text_index['provider']}, indexed_count={text_index['indexed_count']}, "
        f"updated_at={text_index['updated_at']}, reason={text_index['reason']}"
    )
    text_runtime = payload["text_embedding_runtime"]
    print(
        f"[scraifall] Text embedding runtime: model={text_runtime['model_name']}, "
        f"loaded={text_runtime['model_loaded']}, loaded_at={text_runtime['loaded_at']}"
    )
    image_corpus = payload["image_corpus"]
    print(
        f"[scraifall] Image corpus status: universe={_format_set_scope(image_corpus['set_scope'])}, "
        f"total_cards={image_corpus['total_cards']}, cached_normal={image_corpus['cached_cards_by_version'].get('normal', 0)}, "
        f"cached_art_crop={image_corpus['cached_cards_by_version'].get('art_crop', 0)}"
    )
    image_index = payload["image_index"]
    print(
        f"[scraifall] Image index status: status={image_index['status']}, universe={_format_set_scope(image_index['set_scope'])}, version={image_index['image_version']}, "
        f"collection={image_index['collection_name']}, model={image_index['model_name']}, "
        f"indexed_count={image_index['indexed_count']}, cached_source_images={image_index['cached_source_images']}, "
        f"updated_at={image_index['updated_at']}, reason={image_index['reason']}"
    )
    image_runtime = payload["image_embedding_runtime"]
    print(
        f"[scraifall] Image embedding runtime: model={image_runtime['model_name']}, "
        f"loaded={image_runtime['model_loaded']}, loaded_at={image_runtime['loaded_at']}"
    )


def _run_sync(*, force_download: bool, rebuild_db: bool, verbose: bool):
    """Run the shared SQLite sync workflow and print a summary."""

    print("[scraifall] Syncing local card database...")
    report = sync_bulk_data(
        force_download=force_download,
        rebuild_db=rebuild_db,
        verbose=verbose,
    )
    _print_sync_summary(report)
    return report


def _handle_sync(args: argparse.Namespace) -> int:
    _run_sync(
        force_download=args.force_download,
        rebuild_db=args.rebuild_db,
        verbose=_verbosity(args),
    )
    return 0


def _handle_cache_images(args: argparse.Namespace) -> int:
    verbose = _verbosity(args)
    set_codes = _parse_sets(args.sets)
    if args.corpus:
        print(
            "[scraifall] Building image corpus: "
            f"sets={_format_set_scope(set_codes)}, versions=normal,art_crop..."
        )
        image_reports = cache_image_corpus(
            set_codes=set_codes,
            only_missing=True,
            verbose=verbose,
            max_workers=args.workers,
            commit_batch_size=args.commit_batch_size,
        )
        for image_version, image_report in image_reports.items():
            print(
                f"[scraifall] Image corpus {image_version}: downloaded={image_report.downloaded}, "
                f"skipped={image_report.skipped}, failed={image_report.failed}"
            )
    else:
        print(
            "[scraifall] Caching images: "
            f"version={args.image_version}, limit={args.limit}, sets={_format_set_scope(set_codes)}..."
        )
        image_report = cache_images(
            image_version=args.image_version,
            limit=args.limit,
            only_missing=True,
            verbose=verbose,
            set_codes=set_codes,
            max_workers=args.workers,
            commit_batch_size=args.commit_batch_size,
        )
        print(
            f"[scraifall] Image cache complete: downloaded={image_report.downloaded}, "
            f"skipped={image_report.skipped}, failed={image_report.failed}"
        )
    _print_image_cache_status(set_codes)
    print("[scraifall] Next: run `uv run scraifall status` or build the image index.")
    return 0


def _handle_index_text(args: argparse.Namespace) -> int:
    verbose = _verbosity(args)
    if args.rebuild:
        print("[scraifall] Rebuilding semantic text index...")
        report = build_text_index(rebuild=True, verbose=verbose)
        _print_text_index_summary(report, action="rebuilt")
    else:
        print("[scraifall] Ensuring semantic text index...")
        report = ensure_text_index(verbose=verbose)
        _print_text_index_summary(report, action="ready")
    print("[scraifall] Next: run `uv run scraifall status` or start the web app.")
    return 0


def _handle_index_images(args: argparse.Namespace) -> int:
    verbose = _verbosity(args)
    set_codes = _parse_sets(args.sets)
    if args.rebuild:
        print(
            "[scraifall] Rebuilding image-concept index: "
            f"version={args.image_version}, sets={_format_set_scope(set_codes)}..."
        )
        report = build_image_index(
            image_version=args.image_version,
            set_codes=set_codes,
            rebuild=True,
            verbose=verbose,
        )
    else:
        print(
            "[scraifall] Ensuring image-concept index: "
            f"version={args.image_version}, sets={_format_set_scope(set_codes)}..."
        )
        report = ensure_image_index(
            image_version=args.image_version,
            set_codes=set_codes,
            verbose=verbose,
        )
    print(
        f"[scraifall] Image index ready: collection={report.collection_name}, provider={report.provider}, "
        f"indexed_count={report.indexed_count}, rebuilt={report.rebuilt}"
    )
    _print_image_index_status(image_version=args.image_version, set_codes=set_codes)
    print("[scraifall] Next: open `notebooks/06_evaluation.ipynb` to inspect results.")
    return 0


def _handle_status(args: argparse.Namespace) -> int:
    set_codes = _parse_sets(args.sets)
    if args.json:
        print(
            json.dumps(
                _status_payload(set_codes=set_codes, image_version=args.image_version),
                ensure_ascii=False,
                indent=2,
                sort_keys=True,
            )
        )
    else:
        _print_status(set_codes=set_codes, image_version=args.image_version)
    return 0


def _handle_setup_web(args: argparse.Namespace) -> int:
    verbose = _verbosity(args)
    _run_sync(force_download=False, rebuild_db=False, verbose=verbose)
    if args.rebuild_semantic:
        print("[scraifall] Rebuilding semantic text index...")
        report = build_text_index(rebuild=True, verbose=verbose)
        _print_text_index_summary(report, action="rebuilt")
    elif args.semantic:
        print("[scraifall] Ensuring semantic text index...")
        report = ensure_text_index(verbose=verbose)
        _print_text_index_summary(report, action="ready")
    print("[scraifall] Next: run `uv run scraifall serve --reload`.")
    return 0


def _handle_setup_image_search(args: argparse.Namespace) -> int:
    verbose = _verbosity(args)
    set_codes = _parse_sets(args.sets)
    if not set_codes:
        raise SystemExit("--sets is required for `scraifall setup image-search`.")
    if not args.skip_sync:
        _run_sync(force_download=False, rebuild_db=False, verbose=verbose)
    print(
        "[scraifall] Building image corpus: "
        f"sets={_format_set_scope(set_codes)}, versions=normal,art_crop..."
    )
    image_reports = cache_image_corpus(
        set_codes=set_codes,
        only_missing=True,
        verbose=verbose,
        max_workers=args.workers,
        commit_batch_size=args.commit_batch_size,
    )
    for image_version, image_report in image_reports.items():
        print(
            f"[scraifall] Image corpus {image_version}: downloaded={image_report.downloaded}, "
            f"skipped={image_report.skipped}, failed={image_report.failed}"
        )
    if args.rebuild_image_index:
        print(
            "[scraifall] Rebuilding image-concept index: "
            f"version=art_crop, sets={_format_set_scope(set_codes)}..."
        )
        report = build_image_index(
            image_version="art_crop",
            set_codes=set_codes,
            rebuild=True,
            verbose=verbose,
        )
    else:
        print(
            "[scraifall] Ensuring image-concept index: "
            f"version=art_crop, sets={_format_set_scope(set_codes)}..."
        )
        report = ensure_image_index(
            image_version="art_crop",
            set_codes=set_codes,
            verbose=verbose,
        )
    print(
        f"[scraifall] Image index ready: collection={report.collection_name}, provider={report.provider}, "
        f"indexed_count={report.indexed_count}, rebuilt={report.rebuilt}"
    )
    _print_image_cache_status(set_codes)
    _print_image_index_status(image_version="art_crop", set_codes=set_codes)
    persist_default_image_sets(set_codes)
    print(f"[scraifall] Saved default image universe: {_format_set_scope(set_codes)}")
    print("[scraifall] Next: open `notebooks/06_evaluation.ipynb`.")
    return 0


def _handle_config_image_scope(args: argparse.Namespace) -> int:
    """Persist or clear the project-level default image universe."""

    set_codes = [] if args.clear else _parse_sets(args.sets)
    if not args.clear and not set_codes:
        raise SystemExit("--sets is required unless --clear is used.")
    persist_default_image_sets(set_codes)
    if set_codes:
        print(
            "[scraifall] Saved default image universe: "
            f"{_format_set_scope(set_codes)}"
        )
    else:
        print("[scraifall] Cleared default image universe.")
    return 0


def _handle_serve(args: argparse.Namespace) -> int:
    import uvicorn

    url = f"http://{args.host}:{args.port}"
    print(f"[scraifall] Starting local web app at {url}")
    uvicorn.run(
        "mtg_card_intel.web.app:app",
        host=args.host,
        port=args.port,
        reload=args.reload,
    )
    return 0


def _build_parser_sync(subparsers) -> None:
    parser = subparsers.add_parser(
        "sync",
        help="Sync SQLite from the local or remote Scryfall bulk file.",
    )
    parser.add_argument("--force-download", action="store_true")
    parser.add_argument("--rebuild-db", action="store_true")
    parser.add_argument("--quiet", action="store_true", help="Reduce progress logging.")
    parser.set_defaults(handler=_handle_sync)


def _build_parser_cache_images(subparsers) -> None:
    parser = subparsers.add_parser(
        "cache-images",
        help="Cache local image files for one version or the full image corpus.",
    )
    parser.add_argument("--sets", help="Comma-delimited set codes such as LEA,DOM.")
    parser.add_argument(
        "--image-version",
        choices=["normal", "art_crop"],
        default="normal",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Optional maximum number of image rows to cache when not using --corpus.",
    )
    parser.add_argument(
        "--corpus",
        action="store_true",
        help="Cache both normal and art_crop variants for the selected set scope.",
    )
    parser.add_argument(
        "--workers",
        type=int,
        default=DEFAULT_IMAGE_CACHE_WORKERS,
        help="Maximum concurrent image-download workers.",
    )
    parser.add_argument(
        "--commit-batch-size",
        type=int,
        default=DEFAULT_IMAGE_CACHE_COMMIT_BATCH_SIZE,
        help="Number of image-status updates to commit to SQLite per batch.",
    )
    parser.add_argument("--quiet", action="store_true", help="Reduce progress logging.")
    parser.set_defaults(handler=_handle_cache_images)


def _build_parser_index(subparsers) -> None:
    parser = subparsers.add_parser(
        "index",
        help="Manage semantic text and image indexes.",
    )
    index_subparsers = parser.add_subparsers(dest="index_command", required=True)

    text_parser = index_subparsers.add_parser(
        "text",
        help="Build or ensure the semantic text index.",
    )
    text_mode = text_parser.add_mutually_exclusive_group()
    text_mode.add_argument("--ensure", action="store_true", help="Ensure the text index exists.")
    text_mode.add_argument("--rebuild", action="store_true", help="Force a full rebuild.")
    text_parser.add_argument("--quiet", action="store_true", help="Reduce progress logging.")
    text_parser.set_defaults(handler=_handle_index_text)

    image_parser = index_subparsers.add_parser(
        "images",
        help="Build or ensure the image concept index.",
    )
    image_mode = image_parser.add_mutually_exclusive_group()
    image_mode.add_argument(
        "--ensure",
        action="store_true",
        help="Ensure the image index exists.",
    )
    image_mode.add_argument("--rebuild", action="store_true", help="Force a full rebuild.")
    image_parser.add_argument("--sets", help="Comma-delimited set codes such as LEA,DOM.")
    image_parser.add_argument(
        "--image-version",
        choices=["normal", "art_crop"],
        default="art_crop",
    )
    image_parser.add_argument("--quiet", action="store_true", help="Reduce progress logging.")
    image_parser.set_defaults(handler=_handle_index_images)


def _build_parser_status(subparsers) -> None:
    parser = subparsers.add_parser(
        "status",
        help="Show current database, image corpus, and index state.",
    )
    parser.add_argument("--sets", help="Comma-delimited set codes such as LEA,DOM.")
    parser.add_argument(
        "--image-version",
        choices=["normal", "art_crop"],
        default="art_crop",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Emit machine-readable JSON instead of the human summary.",
    )
    parser.set_defaults(handler=_handle_status)


def _build_parser_setup(subparsers) -> None:
    parser = subparsers.add_parser(
        "setup",
        help="Run opinionated setup presets for common workflows.",
    )
    setup_subparsers = parser.add_subparsers(dest="setup_command", required=True)

    web_parser = setup_subparsers.add_parser(
        "web",
        help="Prepare the local SQLite data needed for the web UI.",
    )
    web_mode = web_parser.add_mutually_exclusive_group()
    web_mode.add_argument(
        "--semantic",
        action="store_true",
        help="Ensure the semantic text index exists after sync.",
    )
    web_mode.add_argument(
        "--rebuild-semantic",
        action="store_true",
        help="Force a full rebuild of the semantic text index after sync.",
    )
    web_parser.add_argument("--quiet", action="store_true", help="Reduce progress logging.")
    web_parser.set_defaults(handler=_handle_setup_web)

    image_parser = setup_subparsers.add_parser(
        "image-search",
        help="Prepare a scoped local image-search workflow.",
    )
    image_parser.add_argument("--sets", required=True, help="Comma-delimited set codes such as LEA,DOM.")
    image_parser.add_argument(
        "--rebuild-image-index",
        action="store_true",
        help="Force a full rebuild of the image concept index after caching images.",
    )
    image_parser.add_argument(
        "--skip-sync",
        action="store_true",
        help="Skip SQLite sync and reuse the existing local database.",
    )
    image_parser.add_argument(
        "--workers",
        type=int,
        default=DEFAULT_IMAGE_CACHE_WORKERS,
        help="Maximum concurrent image-download workers during corpus build.",
    )
    image_parser.add_argument(
        "--commit-batch-size",
        type=int,
        default=DEFAULT_IMAGE_CACHE_COMMIT_BATCH_SIZE,
        help="Number of image-status updates to commit to SQLite per batch.",
    )
    image_parser.add_argument("--quiet", action="store_true", help="Reduce progress logging.")
    image_parser.set_defaults(handler=_handle_setup_image_search)


def _build_parser_serve(subparsers) -> None:
    parser = subparsers.add_parser(
        "serve",
        help="Start the local FastAPI web app.",
    )
    parser.add_argument("--reload", action="store_true", help="Enable uvicorn reload mode.")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    parser.set_defaults(handler=_handle_serve)


def _build_parser_config(subparsers) -> None:
    parser = subparsers.add_parser(
        "config",
        help="Persist small project-level defaults such as the default image universe.",
    )
    config_subparsers = parser.add_subparsers(dest="config_command", required=True)

    image_scope_parser = config_subparsers.add_parser(
        "image-scope",
        help="Set or clear the default image universe used by art-search workflows.",
    )
    image_scope_parser.add_argument(
        "--sets",
        help="Comma-delimited set codes such as LEA,DOM.",
    )
    image_scope_parser.add_argument(
        "--clear",
        action="store_true",
        help="Clear the saved default image universe.",
    )
    image_scope_parser.set_defaults(handler=_handle_config_image_scope)


def build_parser() -> argparse.ArgumentParser:
    """Build the top-level ScrAIFall parser with grouped subcommands."""

    parser = argparse.ArgumentParser(
        prog="scraifall",
        description="ScrAIFall command-line workflows for sync, indexing, status, and serving.",
    )
    subparsers = parser.add_subparsers(dest="command")
    _build_parser_sync(subparsers)
    _build_parser_cache_images(subparsers)
    _build_parser_index(subparsers)
    _build_parser_status(subparsers)
    _build_parser_setup(subparsers)
    _build_parser_serve(subparsers)
    _build_parser_config(subparsers)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Run the ScrAIFall CLI from command-line arguments."""

    parser = build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)
    handler = getattr(args, "handler", None)
    if handler is None:
        parser.print_help()
        return 0
    return handler(args)


if __name__ == "__main__":
    raise SystemExit(main())
