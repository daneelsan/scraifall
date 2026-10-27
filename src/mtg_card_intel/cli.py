"""Small command-line helpers for common local ScrAIFall workflows."""

from __future__ import annotations

import argparse
from typing import Sequence

from .config import get_settings
from .ingest import (
    cache_image_corpus,
    cache_images,
    get_image_cache_summary,
    sync_bulk_data,
)
from .retrieval import (
    build_image_index,
    build_text_index,
    ensure_image_index,
    ensure_text_index,
)
from .storage import SQLiteStore


def _parse_image_sets(raw_value: str | None) -> list[str]:
    """Split a comma-delimited set list into normalized lowercase codes."""

    if not raw_value:
        return []
    return [item.strip().lower() for item in raw_value.split(",") if item.strip()]


def _format_set_scope(set_codes: list[str]) -> str:
    """Render a human-friendly set scope label for CLI output."""

    if not set_codes:
        return "all cached sets"
    return ",".join(code.upper() for code in set_codes)


def _print_image_cache_status(set_codes: list[str]) -> None:
    """Print a compact image-corpus coverage summary for the selected scope."""

    summary = get_image_cache_summary(set_codes=set_codes)
    scope = _format_set_scope(summary.set_codes or set_codes)
    print(
        f"[scraifall] Image corpus status: scope={scope}, total_cards={summary.total_cards}, "
        f"cached_normal={summary.cached_cards_by_version.get('normal', 0)}, "
        f"cached_art_crop={summary.cached_cards_by_version.get('art_crop', 0)}"
    )


def _print_image_index_status(*, image_version: str, set_codes: list[str]) -> None:
    """Print the latest image-index state for the selected model and scope."""

    settings = get_settings()
    store = SQLiteStore(settings.database_path)
    store.initialize()
    latest_run = store.get_latest_completed_image_index_run(
        model_name=settings.local_image_embedding_model,
        image_version=image_version,
        set_scope=set_codes,
    )
    source_stats = store.fetch_image_embedding_source_stats(
        image_version=image_version,
        set_codes=set_codes,
    )
    scope = _format_set_scope(set_codes)

    if latest_run is None:
        print(
            f"[scraifall] Image index status: scope={scope}, version={image_version}, "
            f"model={settings.local_image_embedding_model}, cached_source_images={source_stats['cached_count']}, "
            "index=missing"
        )
        return

    print(
        f"[scraifall] Image index status: scope={scope}, version={image_version}, "
        f"model={settings.local_image_embedding_model}, indexed_count={int(latest_run['indexed_count'] or 0)}, "
        f"cached_source_images={source_stats['cached_count']}, last_completed={latest_run['ended_at']}"
    )


def build_parser() -> argparse.ArgumentParser:
    """Build the argument parser for local setup helpers."""

    parser = argparse.ArgumentParser(
        prog="scraifall-setup-web",
        description=(
            "Prepare the local SQLite data and optional extras needed for the ScrAIFall web UI."
        ),
    )
    parser.add_argument(
        "--force-download",
        action="store_true",
        help="Download a fresh Scryfall bulk file even if one already exists locally.",
    )
    parser.add_argument(
        "--rebuild-db",
        action="store_true",
        help="Rebuild SQLite from the local bulk file even if the sync metadata is current.",
    )
    parser.add_argument(
        "--semantic",
        action="store_true",
        help="Also ensure the semantic text index exists after syncing SQLite.",
    )
    parser.add_argument(
        "--rebuild-semantic",
        action="store_true",
        help="Force a full rebuild of the semantic text index after syncing SQLite.",
    )
    parser.add_argument(
        "--image-semantic",
        action="store_true",
        help="Also ensure the image-concept index exists for the selected image scope.",
    )
    parser.add_argument(
        "--rebuild-image-semantic",
        action="store_true",
        help="Force a full rebuild of the image-concept index after syncing SQLite.",
    )
    parser.add_argument(
        "--cache-images",
        action="store_true",
        help="Also cache some image files after syncing SQLite.",
    )
    parser.add_argument(
        "--image-corpus",
        action="store_true",
        help="Build the scoped image corpus using both normal and art_crop variants.",
    )
    parser.add_argument(
        "--image-version",
        choices=["normal", "art_crop"],
        default="normal",
        help="Image version to cache when --cache-images is enabled.",
    )
    parser.add_argument(
        "--image-index-version",
        choices=["normal", "art_crop"],
        default="art_crop",
        help="Image version to use when building or ensuring the image-concept index.",
    )
    parser.add_argument(
        "--image-limit",
        type=int,
        default=50,
        help="Maximum number of images to cache when --cache-images is enabled.",
    )
    parser.add_argument(
        "--image-sets",
        help="Comma-delimited set codes for scoped image caching, for example LEA,LEB.",
    )
    parser.add_argument(
        "--quiet",
        action="store_true",
        help="Reduce progress logging.",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Run the web/demo setup workflow from command-line arguments."""

    parser = build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)
    verbose = not args.quiet
    image_sets = _parse_image_sets(args.image_sets)

    if args.cache_images and args.image_corpus:
        parser.error("Choose either --cache-images or --image-corpus, not both.")

    print("[scraifall] Syncing local card database...")
    sync_report = sync_bulk_data(
        force_download=args.force_download,
        rebuild_db=args.rebuild_db,
        verbose=verbose,
    )
    print(
        f"[scraifall] Sync complete: status={sync_report.status}, rows={sync_report.row_count}, "
        f"downloaded={sync_report.downloaded}, rebuilt_database={sync_report.rebuilt_database}"
    )

    if args.rebuild_semantic:
        print("[scraifall] Rebuilding semantic text index...")
        index_report = build_text_index(rebuild=True, verbose=verbose)
        print(
            f"[scraifall] Semantic index rebuilt: collection={index_report.collection_name}, "
            f"indexed_count={index_report.indexed_count}, rebuilt={index_report.rebuilt}"
        )
    elif args.semantic:
        print("[scraifall] Ensuring semantic text index...")
        index_report = ensure_text_index(verbose=verbose)
        print(
            f"[scraifall] Semantic index ready: collection={index_report.collection_name}, "
            f"indexed_count={index_report.indexed_count}, rebuilt={index_report.rebuilt}"
        )

    image_scope_touched = False
    if args.image_corpus:
        if not image_sets:
            parser.error("--image-corpus requires --image-sets")
        print(
            "[scraifall] Building image corpus: "
            f"sets={','.join(image_sets)}, versions=normal,art_crop..."
        )
        image_reports = cache_image_corpus(
            set_codes=image_sets,
            only_missing=True,
            verbose=verbose,
        )
        for image_version, image_report in image_reports.items():
            print(
                f"[scraifall] Image corpus {image_version}: downloaded={image_report.downloaded}, "
                f"skipped={image_report.skipped}, failed={image_report.failed}"
            )
        image_scope_touched = True
    elif args.cache_images:
        print(
            f"[scraifall] Caching images: version={args.image_version}, limit={args.image_limit}, "
            f"sets={_format_set_scope(image_sets)}..."
        )
        image_report = cache_images(
            image_version=args.image_version,
            limit=args.image_limit,
            only_missing=True,
            verbose=verbose,
            set_codes=image_sets,
        )
        print(
            f"[scraifall] Image cache complete: downloaded={image_report.downloaded}, "
            f"skipped={image_report.skipped}, failed={image_report.failed}"
        )
        image_scope_touched = True

    if args.rebuild_image_semantic:
        print(
            "[scraifall] Rebuilding image-concept index: "
            f"version={args.image_index_version}, sets={_format_set_scope(image_sets)}..."
        )
        image_index_report = build_image_index(
            image_version=args.image_index_version,
            set_codes=image_sets,
            rebuild=True,
            verbose=verbose,
        )
        print(
            f"[scraifall] Image index rebuilt: collection={image_index_report.collection_name}, "
            f"provider={image_index_report.provider}, indexed_count={image_index_report.indexed_count}, "
            f"rebuilt={image_index_report.rebuilt}"
        )
        image_scope_touched = True
    elif args.image_semantic:
        print(
            "[scraifall] Ensuring image-concept index: "
            f"version={args.image_index_version}, sets={_format_set_scope(image_sets)}..."
        )
        image_index_report = ensure_image_index(
            image_version=args.image_index_version,
            set_codes=image_sets,
            verbose=verbose,
        )
        print(
            f"[scraifall] Image index ready: collection={image_index_report.collection_name}, "
            f"provider={image_index_report.provider}, indexed_count={image_index_report.indexed_count}, "
            f"rebuilt={image_index_report.rebuilt}"
        )
        image_scope_touched = True

    if image_scope_touched:
        _print_image_cache_status(image_sets)
        _print_image_index_status(
            image_version=args.image_index_version,
            set_codes=image_sets,
        )
        print("[scraifall] Image concept search can now be tested with:")
        print("[scraifall]   notebooks/06_evaluation.ipynb")

    print("[scraifall] Web UI can now be started with:")
    print("[scraifall]   uv run uvicorn mtg_card_intel.web.app:app --reload")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
