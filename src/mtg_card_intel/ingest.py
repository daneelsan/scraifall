"""Bulk-data ingestion and image caching helpers built on Scryfall exports."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import gzip
import json
import shutil
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Iterable
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

from .config import Settings, get_settings
from .index_state import mark_text_index_stale
from .normalize import build_search_text
from .storage import SQLiteStore
from .types import ImageCacheReport, ImageCacheSummary, SyncReport

DEFAULT_IMAGE_CACHE_WORKERS = 8
DEFAULT_IMAGE_CACHE_COMMIT_BATCH_SIZE = 100


def utcnow_iso() -> str:
    """Return the current UTC timestamp in ISO-8601 format."""

    return datetime.now(tz=UTC).replace(microsecond=0).isoformat()


def _log(verbose: bool, message: str) -> None:
    if verbose:
        print(f"[mtg-card-intel] {message}")


def _normalize_set_codes(set_codes: Iterable[str] | None) -> list[str]:
    """Return normalized lowercase set codes with empty values removed."""

    normalized: list[str] = []
    for set_code in set_codes or []:
        cleaned = str(set_code).strip().lower()
        if cleaned and cleaned not in normalized:
            normalized.append(cleaned)
    return normalized


def _try_fetch_bulk_manifest(settings: Settings, *, verbose: bool) -> dict[str, Any] | None:
    _log(verbose, "Fetching Scryfall bulk manifest...")
    try:
        return fetch_bulk_manifest(settings)
    except Exception as exc:
        _log(verbose, f"Could not fetch bulk manifest: {exc}")
        return None


def _start_sync_run(
    store: SQLiteStore,
    *,
    bulk_type: str,
    download_uri: str | None,
    updated_at: str | None,
    source_etag: str | None,
    local_path: Path,
    verbose: bool,
) -> int:
    _log(verbose, "Recording sync run metadata...")
    return store.start_sync_run(
        bulk_type=bulk_type,
        download_uri=download_uri,
        updated_at=updated_at,
        source_etag=source_etag,
        local_path=str(local_path),
        started_at=utcnow_iso(),
    )


def _load_normalized_records(
    source_path: Path,
    settings: Settings,
    *,
    verbose: bool,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    _log(verbose, f"Streaming and normalizing cards from {source_path}...")
    cards: list[dict[str, Any]] = []
    faces: list[dict[str, Any]] = []
    images: list[dict[str, Any]] = []
    for index, raw_card in enumerate(iter_bulk_cards(source_path), start=1):
        card_record, face_records, image_records = normalize_card(raw_card, settings)
        cards.append(card_record)
        faces.extend(face_records)
        images.extend(image_records)
        if verbose and index % 5000 == 0:
            _log(verbose, f"Normalized {index} cards...")
    _log(
        verbose,
        f"Prepared {len(cards)} cards, {len(faces)} faces, and {len(images)} image records.",
    )
    return cards, faces, images


def _replace_cards_from_bulk(
    store: SQLiteStore,
    source_path: Path,
    *,
    bulk_type: str,
    download_uri: str | None,
    updated_at: str | None,
    source_etag: str | None,
    settings: Settings,
    verbose: bool,
) -> SyncReport:
    run_id = _start_sync_run(
        store,
        bulk_type=bulk_type,
        download_uri=download_uri,
        updated_at=updated_at,
        source_etag=source_etag,
        local_path=source_path,
        verbose=verbose,
    )

    try:
        cards, faces, images = _load_normalized_records(source_path, settings, verbose=verbose)
        _log(verbose, f"Writing {len(cards)} cards to SQLite and rebuilding FTS...")
        row_count = store.replace_cards(cards, faces, images)
        store.finish_sync_run(
            run_id,
            row_count=row_count,
            status="completed",
            ended_at=utcnow_iso(),
            message=None,
        )
        mark_text_index_stale(
            bulk_type=bulk_type,
            source_run_id=run_id,
            bulk_updated_at=updated_at,
            reason="SQLite card data changed after bulk sync",
            settings=settings,
        )
        _log(
            verbose,
            "Semantic index marked as stale; rebuild with build_text_index(...).",
        )
        _log(verbose, f"Sync completed with {row_count} cards.")
        return SyncReport(
            bulk_type=bulk_type,
            status="completed",
            row_count=row_count,
            local_path=source_path,
            download_uri=download_uri,
            updated_at=updated_at,
            skipped=False,
            run_id=run_id,
            downloaded=False,
            rebuilt_database=True,
            semantic_index_stale=True,
        )
    except Exception as exc:
        store.finish_sync_run(
            run_id,
            row_count=0,
            status="failed",
            ended_at=utcnow_iso(),
            message=str(exc),
        )
        raise


def fetch_bulk_manifest(settings: Settings | None = None) -> dict[str, Any]:
    """Fetch the current Scryfall bulk-data manifest as JSON."""

    settings = settings or get_settings()
    request = Request(
        settings.bulk_manifest_url,
        headers={"User-Agent": settings.user_agent, "Accept": "application/json"},
    )
    with urlopen(request, timeout=settings.http_timeout_seconds) as response:
        return json.loads(response.read().decode("utf-8"))


def select_bulk_item(manifest: dict[str, Any], bulk_type: str) -> dict[str, Any]:
    """Return the manifest entry for the requested bulk-data type."""

    for item in manifest.get("data", []):
        if item.get("type") == bulk_type:
            return item
    raise ValueError(f"Bulk data type '{bulk_type}' not found in manifest")


def resolve_bulk_download_uri(bulk_item: dict[str, Any]) -> str:
    """Return the preferred download URL for a bulk-data manifest entry."""

    download_uri = bulk_item.get("jsonl_download_uri") or bulk_item.get("download_uri")
    if not download_uri:
        raise ValueError(
            "Selected bulk item is missing a download URL. "
            f"Available keys: {sorted(bulk_item.keys())}"
        )
    return download_uri


def download_bulk_file(
    download_uri: str, destination: Path, settings: Settings | None = None
) -> Path:
    """Download a bulk-data archive to the requested local destination."""

    settings = settings or get_settings()
    destination.parent.mkdir(parents=True, exist_ok=True)
    request = Request(download_uri, headers={"User-Agent": settings.user_agent})
    with (
        urlopen(request, timeout=settings.http_timeout_seconds) as response,
        destination.open("wb") as handle,
    ):
        shutil.copyfileobj(response, handle)
    return destination


def iter_bulk_cards(local_gzip_path: Path) -> Iterable[dict[str, Any]]:
    """Yield card objects from a gzipped JSONL Scryfall bulk archive."""

    with gzip.open(local_gzip_path, "rt", encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if line:
                yield json.loads(line)


def image_records_for_card(
    card: dict[str, Any],
    default_image_version: str,
    stored_image_versions: tuple[str, ...],
) -> list[dict[str, Any]]:
    """Build image-cache rows for the card root image and any face images."""

    records: list[dict[str, Any]] = []
    image_status = card.get("image_status", "missing")
    allowed_versions = set(stored_image_versions)
    top_level_image_uris = card.get("image_uris") or {}
    if top_level_image_uris:
        for version, remote_url in top_level_image_uris.items():
            if version not in allowed_versions:
                continue
            records.append(
                {
                    "image_id": f"{card['id']}:root:{version}",
                    "card_id": card["id"],
                    "face_index": None,
                    "image_version": version,
                    "remote_url": remote_url,
                    "local_path": None,
                    "status": "pending" if remote_url else image_status,
                }
            )
    for index, face in enumerate(card.get("card_faces") or []):
        face_uris = face.get("image_uris") or {}
        for version, remote_url in face_uris.items():
            if version not in allowed_versions:
                continue
            records.append(
                {
                    "image_id": f"{card['id']}:{index}:{version}",
                    "card_id": card["id"],
                    "face_index": index,
                    "image_version": version,
                    "remote_url": remote_url,
                    "local_path": None,
                    "status": "pending" if remote_url else image_status,
                }
            )
    if default_image_version in allowed_versions and not any(
        record["image_version"] == default_image_version for record in records
    ):
        records.append(
            {
                "image_id": f"{card['id']}:root:{default_image_version}",
                "card_id": card["id"],
                "face_index": None,
                "image_version": default_image_version,
                "remote_url": top_level_image_uris.get(default_image_version),
                "local_path": None,
                "status": (
                    image_status
                    if not top_level_image_uris.get(default_image_version)
                    else "pending"
                ),
            }
        )
    return records


def normalize_card(
    card: dict[str, Any], settings: Settings | None = None
) -> tuple[dict[str, Any], list[dict[str, Any]], list[dict[str, Any]]]:
    """Normalize one raw Scryfall card object into local storage records."""

    settings = settings or get_settings()
    record = {
        "scryfall_id": card["id"],
        "oracle_id": card.get("oracle_id"),
        "name": card["name"],
        "mana_cost": card.get("mana_cost"),
        "cmc": card.get("cmc"),
        "type_line": card.get("type_line"),
        "oracle_text": card.get("oracle_text"),
        "colors": card.get("colors") or [],
        "color_identity": card.get("color_identity") or [],
        "keywords": card.get("keywords") or [],
        "legalities": card.get("legalities") or {},
        "set_code": card.get("set"),
        "collector_number": card.get("collector_number"),
        "rarity": card.get("rarity"),
        "layout": card.get("layout"),
        "image_status": card.get("image_status"),
        "released_at": card.get("released_at"),
        "flavor_text": card.get("flavor_text"),
        "has_image": bool(
            card.get("image_uris")
            or any(face.get("image_uris") for face in card.get("card_faces") or [])
        ),
        "metadata": {
            "arena_id": card.get("arena_id"),
            "artist": card.get("artist"),
            "border_color": card.get("border_color"),
            "finishes": card.get("finishes"),
            "games": card.get("games"),
            "lang": card.get("lang"),
            "prices": card.get("prices"),
        },
    }
    record["search_text"] = build_search_text({**card, **record})

    faces = []
    for index, face in enumerate(card.get("card_faces") or []):
        faces.append(
            {
                "card_id": card["id"],
                "face_index": index,
                "name": face.get("name"),
                "mana_cost": face.get("mana_cost"),
                "type_line": face.get("type_line"),
                "oracle_text": face.get("oracle_text"),
                "flavor_text": face.get("flavor_text"),
                "image_status": card.get("image_status"),
                "image_uris": face.get("image_uris") or {},
                "metadata": {"colors": face.get("colors") or []},
            }
        )

    images = image_records_for_card(
        card,
        settings.default_image_version,
        settings.stored_image_versions,
    )
    return record, faces, images


def sync_bulk_data(
    bulk_type: str = "default_cards",
    force: bool = False,
    force_download: bool = False,
    rebuild_db: bool = False,
    verbose: bool = True,
    settings: Settings | None = None,
) -> SyncReport:
    """Sync card data from a local or remote Scryfall bulk archive into SQLite.

    The default behavior is local-first: reuse an existing downloaded bulk file when
    possible and only fetch a fresh remote copy when the caller explicitly requests
    it or no local archive exists.

    Args:
        bulk_type: Scryfall bulk-data type to sync.
        force: Backward-compatible alias for forcing both download and rebuild.
        force_download: Whether to redownload the bulk archive from Scryfall.
        rebuild_db: Whether to rebuild SQLite from the local bulk archive.
        verbose: Whether to print progress messages.
        settings: Optional runtime settings override.

    Returns:
        A ``SyncReport`` describing what work was performed.
    """

    settings = settings or get_settings()
    settings.ensure_directories()
    store = SQLiteStore(settings.database_path)
    store.initialize()

    if force:
        force_download = True
        rebuild_db = True

    local_path = settings.raw_dir / f"{bulk_type}.jsonl.gz"
    latest = store.get_latest_completed_sync(bulk_type)
    manifest: dict[str, Any] | None = None
    bulk_item: dict[str, Any] | None = None
    download_uri: str | None = latest["download_uri"] if latest else None
    updated_at: str | None = latest["updated_at"] if latest else None
    source_etag: str | None = latest["source_etag"] if latest else None

    if local_path.exists() and not force_download:
        _log(verbose, f"Bulk is already in the local cache: {local_path}")
        manifest = _try_fetch_bulk_manifest(settings, verbose=verbose)
        if manifest is not None:
            bulk_item = select_bulk_item(manifest, bulk_type)
            download_uri = resolve_bulk_download_uri(bulk_item)
            remote_updated_at = bulk_item.get("updated_at")
            source_etag = bulk_item.get("content_type")
            if latest and remote_updated_at and latest["updated_at"] != remote_updated_at:
                _log(
                    verbose,
                    "Remote bulk is newer, but reusing the local copy. "
                    "Pass force_download=True to refresh.",
                )
            updated_at = updated_at or remote_updated_at

        if latest and not rebuild_db:
            _log(
                verbose,
                "SQLite is already synced with the local bulk. Skipping rebuild.",
            )
            return SyncReport(
                bulk_type=bulk_type,
                status="completed",
                row_count=int(latest["row_count"]),
                local_path=local_path,
                download_uri=download_uri,
                updated_at=updated_at,
                skipped=True,
                run_id=int(latest["id"]),
                message="Bulk already available locally; database already synced",
                downloaded=False,
                rebuilt_database=False,
                semantic_index_stale=False,
            )

        _log(verbose, "Rebuilding SQLite from the local bulk file...")
        return _replace_cards_from_bulk(
            store,
            local_path,
            bulk_type=bulk_type,
            download_uri=download_uri,
            updated_at=updated_at,
            source_etag=source_etag,
            settings=settings,
            verbose=verbose,
        )

    _log(verbose, "Downloading fresh bulk data from Scryfall...")
    manifest = fetch_bulk_manifest(settings)
    bulk_item = select_bulk_item(manifest, bulk_type)
    download_uri = resolve_bulk_download_uri(bulk_item)
    updated_at = bulk_item.get("updated_at")
    source_etag = bulk_item.get("content_type")

    _log(verbose, f"Downloading bulk to {local_path}...")
    download_bulk_file(download_uri, local_path, settings)
    report = _replace_cards_from_bulk(
        store,
        local_path,
        bulk_type=bulk_type,
        download_uri=download_uri,
        updated_at=updated_at,
        source_etag=source_etag,
        settings=settings,
        verbose=verbose,
    )
    report.downloaded = True
    return report


def _download_binary(url: str, destination: Path, settings: Settings) -> None:
    request = Request(url, headers={"User-Agent": settings.user_agent})
    destination.parent.mkdir(parents=True, exist_ok=True)
    with (
        urlopen(request, timeout=settings.http_timeout_seconds) as response,
        destination.open("wb") as handle,
    ):
        shutil.copyfileobj(response, handle)


def _clean_cached_image_path(local_path: str | Path) -> Path:
    """Return a filesystem-safe cached image path without URL query fragments."""

    path = Path(local_path)
    if "?" not in path.name:
        return path
    return path.with_name(path.name.split("?", 1)[0])


def _target_image_path(settings: Settings, row: Any, remote_url: str) -> Path:
    """Build the local cache path for one image row using the URL path suffix only."""

    parsed_path = urlsplit(remote_url).path
    suffix = Path(parsed_path).suffix or ".jpg"
    return settings.images_dir / row["card_id"] / f"{row['image_id'].replace(':', '_')}{suffix}"


def _repair_legacy_cached_image(row: Any) -> str | None:
    """Rename legacy cached files whose names accidentally included query strings."""

    local_path = row["local_path"]
    if not local_path:
        return None
    legacy_path = Path(local_path)
    clean_path = _clean_cached_image_path(legacy_path)
    if legacy_path == clean_path:
        return str(clean_path)
    if legacy_path.exists() and not clean_path.exists():
        clean_path.parent.mkdir(parents=True, exist_ok=True)
        legacy_path.rename(clean_path)
    if clean_path.exists():
        return str(clean_path)
    return str(clean_path)


def _cache_images_impl(
    store: SQLiteStore,
    *,
    image_version: str,
    limit: int | None,
    only_missing: bool,
    verbose: bool,
    settings: Settings,
    set_codes: list[str] | None,
    max_workers: int,
    commit_batch_size: int,
) -> ImageCacheReport:
    """Download one image variant into the local cache and return its summary."""

    rows = store.fetch_images_to_cache(
        image_version=image_version,
        only_missing=only_missing,
        limit=limit,
        set_codes=set_codes,
    )

    scope_suffix = f" for sets={','.join(set_codes)}" if set_codes else ""
    _log(
        verbose,
        f"Caching image_version={image_version!r} for {len(rows)} image records{scope_suffix}...",
    )

    downloaded = 0
    skipped = 0
    failed = 0
    total = len(rows)
    batch_size = max(1, int(commit_batch_size))

    def _persist_batches(
        downloaded_updates: list[tuple[str, str, str, str]],
        failed_updates: list[tuple[str, str]],
    ) -> None:
        if downloaded_updates:
            store.mark_images_downloaded_bulk(downloaded_updates)
            downloaded_updates.clear()
        if failed_updates:
            store.mark_images_failed_bulk(failed_updates)
            failed_updates.clear()

    def _process_image_row(row: dict[str, Any]) -> tuple[str, str, str | None, str | None]:
        remote_url = row["remote_url"]
        if not remote_url:
            return ("failed", row["image_id"], None, row["status"] or "missing")

        existing_local_path = _repair_legacy_cached_image(row)
        local_path = _target_image_path(settings, row, remote_url)
        if existing_local_path and Path(existing_local_path).exists() and not local_path.exists():
            local_path.parent.mkdir(parents=True, exist_ok=True)
            Path(existing_local_path).rename(local_path)
        if only_missing and local_path.exists():
            return ("skipped", row["image_id"], str(local_path), "downloaded")

        local_path.parent.mkdir(parents=True, exist_ok=True)
        try:
            _download_binary(remote_url, local_path, settings)
            return ("downloaded", row["image_id"], str(local_path), "downloaded")
        except Exception:
            return ("failed", row["image_id"], None, "failed")

    row_dicts = [dict(row) for row in rows]
    downloaded_updates: list[tuple[str, str, str, str]] = []
    failed_updates: list[tuple[str, str]] = []

    effective_workers = max(1, int(max_workers))
    if effective_workers == 1:
        processed_results = map(_process_image_row, row_dicts)
    else:
        executor = ThreadPoolExecutor(max_workers=effective_workers)
        processed_results = executor.map(_process_image_row, row_dicts)

    try:
        for index, (result_kind, image_id, local_path, status) in enumerate(processed_results, start=1):
            if result_kind == "downloaded":
                downloaded += 1
                downloaded_updates.append((str(local_path), str(status), utcnow_iso(), image_id))
            elif result_kind == "skipped":
                skipped += 1
                downloaded_updates.append((str(local_path), str(status), utcnow_iso(), image_id))
            else:
                failed += 1
                failed_updates.append((str(status), image_id))

            if len(downloaded_updates) + len(failed_updates) >= batch_size:
                _persist_batches(downloaded_updates, failed_updates)

            if verbose and (index == 1 or index % 25 == 0 or index == total):
                _log(
                    verbose,
                    f"Processed {index}/{total} images: downloaded={downloaded}, skipped={skipped}, failed={failed}",
                )
    finally:
        if effective_workers != 1:
            executor.shutdown(wait=True)

    _persist_batches(downloaded_updates, failed_updates)

    _log(
        verbose,
        f"Image cache completed: downloaded={downloaded}, skipped={skipped}, failed={failed}",
    )

    return ImageCacheReport(
        requested=len(rows),
        downloaded=downloaded,
        skipped=skipped,
        failed=failed,
        image_version=image_version,
    )


def cache_images(
    image_version: str = "art_crop",
    limit: int | None = None,
    only_missing: bool = True,
    verbose: bool = True,
    set_codes: Iterable[str] | None = None,
    settings: Settings | None = None,
    max_workers: int = DEFAULT_IMAGE_CACHE_WORKERS,
    commit_batch_size: int = DEFAULT_IMAGE_CACHE_COMMIT_BATCH_SIZE,
) -> ImageCacheReport:
    """Download referenced card images into the local on-disk cache.

    Args:
        image_version: Scryfall image variant to cache.
        limit: Maximum number of image rows to process in this run.
        only_missing: Whether to skip files that already exist locally.
        verbose: Whether to print progress messages.
        set_codes: Optional set-code subset for the image corpus workflow.
        settings: Optional runtime settings override.
        max_workers: Maximum concurrent download workers.
        commit_batch_size: Number of SQLite image-status updates to commit per batch.

    Returns:
        An ``ImageCacheReport`` summarizing the cache run.
    """

    settings = settings or get_settings()
    settings.ensure_directories()
    if image_version not in settings.stored_image_versions:
        raise ValueError(f"Unsupported image_version={image_version!r}")
    store = SQLiteStore(settings.database_path)
    store.initialize()
    normalized_set_codes = _normalize_set_codes(set_codes)
    run_id = store.start_image_cache_run(
        image_versions=[image_version],
        set_scope=normalized_set_codes,
        only_missing=only_missing,
        started_at=utcnow_iso(),
    )
    try:
        report = _cache_images_impl(
            store,
            image_version=image_version,
            limit=limit,
            only_missing=only_missing,
            verbose=verbose,
            settings=settings,
            set_codes=normalized_set_codes,
            max_workers=max_workers,
            commit_batch_size=commit_batch_size,
        )
        store.finish_image_cache_run(
            run_id,
            requested_count=report.requested,
            downloaded_count=report.downloaded,
            skipped_count=report.skipped,
            failed_count=report.failed,
            status="completed",
            ended_at=utcnow_iso(),
            message=None,
        )
        return report
    except Exception as exc:
        store.finish_image_cache_run(
            run_id,
            requested_count=0,
            downloaded_count=0,
            skipped_count=0,
            failed_count=0,
            status="failed",
            ended_at=utcnow_iso(),
            message=str(exc),
        )
        raise


def cache_image_corpus(
    set_codes: Iterable[str],
    image_versions: tuple[str, ...] = ("normal", "art_crop"),
    only_missing: bool = True,
    verbose: bool = True,
    settings: Settings | None = None,
    max_workers: int = DEFAULT_IMAGE_CACHE_WORKERS,
    commit_batch_size: int = DEFAULT_IMAGE_CACHE_COMMIT_BATCH_SIZE,
) -> dict[str, ImageCacheReport]:
    """Build a persistent image corpus for the selected sets and image versions."""

    settings = settings or get_settings()
    settings.ensure_directories()
    normalized_set_codes = _normalize_set_codes(set_codes)
    if not normalized_set_codes:
        raise ValueError("cache_image_corpus() requires at least one set code")
    unsupported_versions = [
        image_version
        for image_version in image_versions
        if image_version not in settings.stored_image_versions
    ]
    if unsupported_versions:
        raise ValueError(f"Unsupported image versions: {unsupported_versions}")

    store = SQLiteStore(settings.database_path)
    store.initialize()
    run_id = store.start_image_cache_run(
        image_versions=list(image_versions),
        set_scope=normalized_set_codes,
        only_missing=only_missing,
        started_at=utcnow_iso(),
    )

    _log(
        verbose,
        f"Building image corpus for sets={','.join(normalized_set_codes)} and versions={','.join(image_versions)}...",
    )

    try:
        reports: dict[str, ImageCacheReport] = {}
        requested_total = 0
        downloaded_total = 0
        skipped_total = 0
        failed_total = 0
        for image_version in image_versions:
            report = _cache_images_impl(
                store,
                image_version=image_version,
                limit=None,
                only_missing=only_missing,
                verbose=verbose,
                settings=settings,
                set_codes=normalized_set_codes,
                max_workers=max_workers,
                commit_batch_size=commit_batch_size,
            )
            reports[image_version] = report
            requested_total += report.requested
            downloaded_total += report.downloaded
            skipped_total += report.skipped
            failed_total += report.failed

        store.finish_image_cache_run(
            run_id,
            requested_count=requested_total,
            downloaded_count=downloaded_total,
            skipped_count=skipped_total,
            failed_count=failed_total,
            status="completed",
            ended_at=utcnow_iso(),
            message=None,
        )
        return reports
    except Exception as exc:
        store.finish_image_cache_run(
            run_id,
            requested_count=0,
            downloaded_count=0,
            skipped_count=0,
            failed_count=0,
            status="failed",
            ended_at=utcnow_iso(),
            message=str(exc),
        )
        raise


def get_image_cache_summary(
    set_codes: Iterable[str] | None = None,
    settings: Settings | None = None,
) -> ImageCacheSummary:
    """Return image-corpus coverage counts for all cards or a set-scoped subset."""

    settings = settings or get_settings()
    store = SQLiteStore(settings.database_path)
    store.initialize()
    payload = store.fetch_image_cache_summary(set_codes=_normalize_set_codes(set_codes))
    return ImageCacheSummary(
        set_codes=payload["set_codes"],
        total_cards=payload["total_cards"],
        cached_cards_by_version=payload["cached_cards_by_version"],
    )
