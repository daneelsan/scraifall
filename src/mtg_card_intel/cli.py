"""Small command-line helpers for common local ScrAIFall workflows."""

from __future__ import annotations

import argparse
from typing import Sequence

from .ingest import cache_images, sync_bulk_data
from .retrieval import build_text_index, ensure_text_index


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
        "--cache-images",
        action="store_true",
        help="Also cache some image files after syncing SQLite.",
    )
    parser.add_argument(
        "--image-version",
        choices=["normal", "art_crop"],
        default="normal",
        help="Image version to cache when --cache-images is enabled.",
    )
    parser.add_argument(
        "--image-limit",
        type=int,
        default=50,
        help="Maximum number of images to cache when --cache-images is enabled.",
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

    if args.cache_images:
        print(
            f"[scraifall] Caching images: version={args.image_version}, limit={args.image_limit}..."
        )
        image_report = cache_images(
            image_version=args.image_version,
            limit=args.image_limit,
            only_missing=True,
            verbose=verbose,
        )
        print(
            f"[scraifall] Image cache complete: downloaded={image_report.downloaded}, "
            f"skipped={image_report.skipped}, failed={image_report.failed}"
        )

    print("[scraifall] Web UI can now be started with:")
    print("[scraifall]   uv run uvicorn mtg_card_intel.web.app:app --reload")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
