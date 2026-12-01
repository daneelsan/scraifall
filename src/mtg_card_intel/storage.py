"""SQLite storage helpers for normalized cards, images, tags, and FTS."""

from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterable, Iterator

from .normalize import coerce_json_dict, coerce_json_list
from .types import CardRecord

SCHEMA_SQL = """
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS cards (
    scryfall_id TEXT PRIMARY KEY,
    oracle_id TEXT,
    name TEXT NOT NULL,
    mana_cost TEXT,
    cmc REAL,
    type_line TEXT,
    oracle_text TEXT,
    search_text TEXT,
    colors TEXT,
    color_identity TEXT,
    keywords TEXT,
    legalities TEXT,
    set_code TEXT,
    collector_number TEXT,
    rarity TEXT,
    layout TEXT,
    image_status TEXT,
    released_at TEXT,
    flavor_text TEXT,
    has_image INTEGER DEFAULT 0,
    metadata_json TEXT
);

CREATE TABLE IF NOT EXISTS card_faces (
    card_id TEXT NOT NULL,
    face_index INTEGER NOT NULL,
    name TEXT,
    mana_cost TEXT,
    type_line TEXT,
    oracle_text TEXT,
    flavor_text TEXT,
    image_status TEXT,
    image_uris TEXT,
    metadata_json TEXT,
    PRIMARY KEY (card_id, face_index),
    FOREIGN KEY(card_id) REFERENCES cards(scryfall_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS images (
    image_id TEXT PRIMARY KEY,
    card_id TEXT NOT NULL,
    face_index INTEGER,
    image_version TEXT NOT NULL,
    remote_url TEXT,
    local_path TEXT,
    status TEXT NOT NULL,
    downloaded_at TEXT,
    FOREIGN KEY(card_id) REFERENCES cards(scryfall_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS art_tags (
    card_id TEXT NOT NULL,
    tag TEXT NOT NULL,
    source TEXT DEFAULT 'manual',
    PRIMARY KEY (card_id, tag),
    FOREIGN KEY(card_id) REFERENCES cards(scryfall_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS oracle_tags (
    card_id TEXT NOT NULL,
    tag TEXT NOT NULL,
    source TEXT DEFAULT 'manual',
    PRIMARY KEY (card_id, tag),
    FOREIGN KEY(card_id) REFERENCES cards(scryfall_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS bulk_sync_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    bulk_type TEXT NOT NULL,
    download_uri TEXT,
    updated_at TEXT,
    source_etag TEXT,
    local_path TEXT,
    row_count INTEGER DEFAULT 0,
    status TEXT NOT NULL,
    message TEXT,
    started_at TEXT NOT NULL,
    ended_at TEXT
);

CREATE TABLE IF NOT EXISTS image_cache_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    image_versions TEXT NOT NULL,
    set_scope TEXT,
    only_missing INTEGER NOT NULL,
    requested_count INTEGER DEFAULT 0,
    downloaded_count INTEGER DEFAULT 0,
    skipped_count INTEGER DEFAULT 0,
    failed_count INTEGER DEFAULT 0,
    status TEXT NOT NULL,
    message TEXT,
    started_at TEXT NOT NULL,
    ended_at TEXT
);

CREATE TABLE IF NOT EXISTS image_index_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    model_name TEXT NOT NULL,
    image_version TEXT NOT NULL,
    set_scope TEXT,
    indexed_count INTEGER DEFAULT 0,
    skipped_count INTEGER DEFAULT 0,
    failed_count INTEGER DEFAULT 0,
    status TEXT NOT NULL,
    message TEXT,
    started_at TEXT NOT NULL,
    ended_at TEXT
);

CREATE VIRTUAL TABLE IF NOT EXISTS cards_fts USING fts5(
    name,
    oracle_text,
    type_line,
    search_text,
    content=''
);

CREATE INDEX IF NOT EXISTS idx_cards_set_code ON cards(set_code);
CREATE INDEX IF NOT EXISTS idx_cards_oracle_id_release ON cards(oracle_id, released_at, name, scryfall_id);
CREATE INDEX IF NOT EXISTS idx_images_cached_card_lookup
    ON images(card_id, image_version, face_index, image_id)
    WHERE status = 'downloaded'
      AND local_path IS NOT NULL
      AND local_path != '';
"""


@contextmanager
def connect(db_path: Path) -> Iterator[sqlite3.Connection]:
    """Yield a SQLite connection configured with row access by column name."""

    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
    finally:
        conn.close()


class SQLiteStore:
    """Storage facade over the local SQLite database used by the project."""

    def __init__(self, db_path: Path):
        self.db_path = db_path

    def initialize(self) -> None:
        """Create the SQLite schema if it does not already exist."""

        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with connect(self.db_path) as conn:
            conn.executescript(SCHEMA_SQL)
            conn.commit()

    def start_sync_run(
        self,
        *,
        bulk_type: str,
        download_uri: str | None,
        updated_at: str | None,
        source_etag: str | None,
        local_path: str | None,
        started_at: str,
        status: str = "started",
        message: str | None = None,
    ) -> int:
        """Record the start of a bulk-sync attempt and return its run ID."""

        with connect(self.db_path) as conn:
            cursor = conn.execute(
                """
                INSERT INTO bulk_sync_runs (
                    bulk_type, download_uri, updated_at, source_etag, local_path,
                    row_count, status, message, started_at
                ) VALUES (?, ?, ?, ?, ?, 0, ?, ?, ?)
                """,
                (
                    bulk_type,
                    download_uri,
                    updated_at,
                    source_etag,
                    local_path,
                    status,
                    message,
                    started_at,
                ),
            )
            conn.commit()
            return int(cursor.lastrowid)

    def finish_sync_run(
        self,
        run_id: int,
        *,
        row_count: int,
        status: str,
        ended_at: str,
        message: str | None = None,
    ) -> None:
        """Finalize a bulk-sync run with status, row count, and end time."""

        with connect(self.db_path) as conn:
            conn.execute(
                "UPDATE bulk_sync_runs SET row_count = ?, status = ?, ended_at = ?, message = ? WHERE id = ?",
                (row_count, status, ended_at, message, run_id),
            )
            conn.commit()

    def start_image_cache_run(
        self,
        *,
        image_versions: list[str],
        set_scope: list[str] | None,
        only_missing: bool,
        started_at: str,
        status: str = "started",
        message: str | None = None,
    ) -> int:
        """Record the start of an image-cache workflow and return its run ID."""

        with connect(self.db_path) as conn:
            cursor = conn.execute(
                """
                INSERT INTO image_cache_runs (
                    image_versions, set_scope, only_missing, requested_count,
                    downloaded_count, skipped_count, failed_count, status, message, started_at
                ) VALUES (?, ?, ?, 0, 0, 0, 0, ?, ?, ?)
                """,
                (
                    json.dumps(image_versions),
                    json.dumps(set_scope or []),
                    int(bool(only_missing)),
                    status,
                    message,
                    started_at,
                ),
            )
            conn.commit()
            return int(cursor.lastrowid)

    def finish_image_cache_run(
        self,
        run_id: int,
        *,
        requested_count: int,
        downloaded_count: int,
        skipped_count: int,
        failed_count: int,
        status: str,
        ended_at: str,
        message: str | None = None,
    ) -> None:
        """Finalize an image-cache workflow with counts and completion status."""

        with connect(self.db_path) as conn:
            conn.execute(
                """
                UPDATE image_cache_runs
                SET requested_count = ?, downloaded_count = ?, skipped_count = ?,
                    failed_count = ?, status = ?, ended_at = ?, message = ?
                WHERE id = ?
                """,
                (
                    requested_count,
                    downloaded_count,
                    skipped_count,
                    failed_count,
                    status,
                    ended_at,
                    message,
                    run_id,
                ),
            )
            conn.commit()

    def get_latest_completed_sync(self, bulk_type: str) -> sqlite3.Row | None:
        """Return the most recent completed sync row for a bulk-data type."""

        with connect(self.db_path) as conn:
            cursor = conn.execute(
                """
                SELECT *
                FROM bulk_sync_runs
                WHERE bulk_type = ? AND status = 'completed'
                ORDER BY id DESC
                LIMIT 1
                """,
                (bulk_type,),
            )
            return cursor.fetchone()

    def get_total_card_count(self) -> int:
        """Return the total number of cards currently stored in SQLite."""

        with connect(self.db_path) as conn:
            row = conn.execute("SELECT COUNT(*) AS card_count FROM cards").fetchone()
        return int(row["card_count"] or 0)

    def get_latest_completed_image_cache_run(
        self,
        *,
        set_scope: list[str] | None,
    ) -> sqlite3.Row | None:
        """Return the most recent completed image-cache run for one scope."""

        with connect(self.db_path) as conn:
            cursor = conn.execute(
                """
                SELECT *
                FROM image_cache_runs
                WHERE set_scope = ? AND status = 'completed'
                ORDER BY id DESC
                LIMIT 1
                """,
                (json.dumps(set_scope or []),),
            )
            return cursor.fetchone()

    def start_image_index_run(
        self,
        *,
        model_name: str,
        image_version: str,
        set_scope: list[str] | None,
        started_at: str,
        status: str = "started",
        message: str | None = None,
    ) -> int:
        """Record the start of an image-indexing workflow and return its run ID."""

        with connect(self.db_path) as conn:
            cursor = conn.execute(
                """
                INSERT INTO image_index_runs (
                    model_name, image_version, set_scope, indexed_count,
                    skipped_count, failed_count, status, message, started_at
                ) VALUES (?, ?, ?, 0, 0, 0, ?, ?, ?)
                """,
                (
                    model_name,
                    image_version,
                    json.dumps(set_scope or []),
                    status,
                    message,
                    started_at,
                ),
            )
            conn.commit()
            return int(cursor.lastrowid)

    def finish_image_index_run(
        self,
        run_id: int,
        *,
        indexed_count: int,
        skipped_count: int,
        failed_count: int,
        status: str,
        ended_at: str,
        message: str | None = None,
    ) -> None:
        """Finalize an image-indexing workflow with counts and completion status."""

        with connect(self.db_path) as conn:
            conn.execute(
                """
                UPDATE image_index_runs
                SET indexed_count = ?, skipped_count = ?, failed_count = ?,
                    status = ?, ended_at = ?, message = ?
                WHERE id = ?
                """,
                (
                    indexed_count,
                    skipped_count,
                    failed_count,
                    status,
                    ended_at,
                    message,
                    run_id,
                ),
            )
            conn.commit()

    def get_latest_completed_image_index_run(
        self,
        *,
        model_name: str,
        image_version: str,
        set_scope: list[str] | None,
    ) -> sqlite3.Row | None:
        """Return the most recent completed image-index run for one scope."""

        with connect(self.db_path) as conn:
            cursor = conn.execute(
                """
                SELECT *
                FROM image_index_runs
                WHERE model_name = ?
                  AND image_version = ?
                  AND set_scope = ?
                  AND status = 'completed'
                ORDER BY id DESC
                LIMIT 1
                """,
                (model_name, image_version, json.dumps(set_scope or [])),
            )
            return cursor.fetchone()

    def list_completed_image_index_runs(
        self,
        *,
        model_name: str,
        image_version: str,
    ) -> list[sqlite3.Row]:
        """Return completed image-index runs for one model and image version."""

        with connect(self.db_path) as conn:
            cursor = conn.execute(
                """
                SELECT *
                FROM image_index_runs
                WHERE model_name = ?
                  AND image_version = ?
                  AND status = 'completed'
                ORDER BY id DESC
                """,
                (model_name, image_version),
            )
            return cursor.fetchall()

    def replace_cards(
        self,
        cards: Iterable[dict[str, Any]],
        faces: Iterable[dict[str, Any]],
        images: Iterable[dict[str, Any]],
    ) -> int:
        """Replace all normalized card, face, image, and FTS rows in one transaction."""

        with connect(self.db_path) as conn:
            conn.execute("DELETE FROM card_faces")
            conn.execute("DELETE FROM images")
            conn.execute("DELETE FROM cards")
            self._clear_fts(conn)
            card_count = 0
            for record in cards:
                conn.execute(
                    """
                    INSERT INTO cards (
                        scryfall_id, oracle_id, name, mana_cost, cmc, type_line, oracle_text,
                        search_text, colors, color_identity, keywords, legalities, set_code,
                        collector_number, rarity, layout, image_status, released_at, flavor_text,
                        has_image, metadata_json
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        record["scryfall_id"],
                        record.get("oracle_id"),
                        record["name"],
                        record.get("mana_cost"),
                        record.get("cmc"),
                        record.get("type_line"),
                        record.get("oracle_text"),
                        record.get("search_text", ""),
                        json.dumps(record.get("colors") or []),
                        json.dumps(record.get("color_identity") or []),
                        json.dumps(record.get("keywords") or []),
                        json.dumps(record.get("legalities") or {}),
                        record.get("set_code"),
                        record.get("collector_number"),
                        record.get("rarity"),
                        record.get("layout"),
                        record.get("image_status"),
                        record.get("released_at"),
                        record.get("flavor_text"),
                        int(bool(record.get("has_image"))),
                        json.dumps(record.get("metadata") or {}),
                    ),
                )
                card_count += 1
            for face in faces:
                conn.execute(
                    """
                    INSERT INTO card_faces (
                        card_id, face_index, name, mana_cost, type_line, oracle_text,
                        flavor_text, image_status, image_uris, metadata_json
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        face["card_id"],
                        face["face_index"],
                        face.get("name"),
                        face.get("mana_cost"),
                        face.get("type_line"),
                        face.get("oracle_text"),
                        face.get("flavor_text"),
                        face.get("image_status"),
                        json.dumps(face.get("image_uris") or {}),
                        json.dumps(face.get("metadata") or {}),
                    ),
                )
            for image in images:
                conn.execute(
                    """
                    INSERT INTO images (
                        image_id, card_id, face_index, image_version, remote_url,
                        local_path, status, downloaded_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        image["image_id"],
                        image["card_id"],
                        image.get("face_index"),
                        image["image_version"],
                        image.get("remote_url"),
                        image.get("local_path"),
                        image["status"],
                        image.get("downloaded_at"),
                    ),
                )
            self._rebuild_fts(conn)
            conn.commit()
            return card_count

    def _clear_fts(self, conn: sqlite3.Connection) -> None:
        conn.execute("INSERT INTO cards_fts(cards_fts) VALUES('delete-all')")

    def _rebuild_fts(self, conn: sqlite3.Connection) -> None:
        self._clear_fts(conn)
        conn.execute("""
            INSERT INTO cards_fts(rowid, name, oracle_text, type_line, search_text)
            SELECT rowid, name, COALESCE(oracle_text, ''), COALESCE(type_line, ''), COALESCE(search_text, '')
            FROM cards
            """)

    def fetch_card_by_id(self, card_id: str) -> CardRecord | None:
        """Return one card by Scryfall card ID, or ``None`` if missing."""

        with connect(self.db_path) as conn:
            row = conn.execute("SELECT * FROM cards WHERE scryfall_id = ?", (card_id,)).fetchone()
            return row_to_card(row) if row else None

    def fetch_earliest_printing_by_oracle_id(
        self, oracle_id: str, filters: dict[str, Any] | None = None
    ) -> CardRecord | None:
        """Return the earliest printing known for a shared Oracle card identity."""

        where_sql, params = build_filter_sql(filters)
        with connect(self.db_path) as conn:
            row = conn.execute(
                (
                    "SELECT * FROM cards WHERE oracle_id = ?"
                    f"{where_sql} ORDER BY released_at ASC, name ASC, scryfall_id ASC LIMIT 1"
                ),
                [oracle_id, *params],
            ).fetchone()
            return row_to_card(row) if row else None

    def fetch_card_by_name(
        self, name: str, filters: dict[str, Any] | None = None
    ) -> CardRecord | None:
        """Return the earliest exact name match, case-insensitively."""

        where_sql, params = build_filter_sql(filters)
        with connect(self.db_path) as conn:
            row = conn.execute(
                (
                    "SELECT * FROM cards WHERE lower(name) = lower(?)"
                    f"{where_sql} ORDER BY released_at ASC LIMIT 1"
                ),
                [name, *params],
            ).fetchone()
            return row_to_card(row) if row else None

    def fetch_all_names(self, filters: dict[str, Any] | None = None) -> list[str]:
        """Return every stored card name sorted alphabetically."""

        where_sql, params = build_filter_sql(filters)
        with connect(self.db_path) as conn:
            rows = conn.execute(f"SELECT name FROM cards WHERE 1=1{where_sql} ORDER BY name", params).fetchall()
            return [row[0] for row in rows]

    def search_name_like(
        self, query: str, limit: int = 10, filters: dict[str, Any] | None = None
    ) -> list[CardRecord]:
        """Return partial name matches ordered by release date and name."""

        pattern = f"%{query}%"
        where_sql, params = build_filter_sql(filters)
        with connect(self.db_path) as conn:
            rows = conn.execute(
                (
                    "SELECT * FROM cards WHERE name LIKE ? COLLATE NOCASE"
                    f"{where_sql} ORDER BY name LIMIT ?"
                ),
                [pattern, *params, limit],
            ).fetchall()
            return [row_to_card(row) for row in rows]

    def search_fts(
        self,
        query: str,
        limit: int = 10,
        filters: dict[str, Any] | None = None,
        columns: tuple[str, ...] | None = None,
    ) -> list[tuple[CardRecord, float]]:
        """Run an FTS5 lexical query and return cards with normalized scores."""

        where_clause, params = build_filter_sql(filters)
        match_query = _scoped_fts_query(query, columns=columns)
        sql = f"""
            SELECT cards.*, bm25(cards_fts) AS rank
            FROM cards_fts
            JOIN cards ON cards.rowid = cards_fts.rowid
            WHERE cards_fts MATCH ? {where_clause}
            ORDER BY rank
            LIMIT ?
        """
        with connect(self.db_path) as conn:
            rows = conn.execute(sql, [match_query, *params, limit]).fetchall()
            return [(row_to_card(row), lexical_score(row["rank"])) for row in rows]

    def filter_cards(
        self, filters: dict[str, Any] | None = None, limit: int = 100
    ) -> list[CardRecord]:
        """Return cards that satisfy the provided structured SQLite filters."""

        where_clause, params = build_filter_sql(filters)
        sql = f"SELECT * FROM cards WHERE 1=1 {where_clause} ORDER BY name LIMIT ?"
        with connect(self.db_path) as conn:
            rows = conn.execute(sql, [*params, limit]).fetchall()
            return [row_to_card(row) for row in rows]

    def filter_card_ids(
        self, filters: dict[str, Any] | None = None, limit: int | None = None
    ) -> set[str]:
        """Return the IDs of cards that satisfy the provided structured filters."""

        where_clause, params = build_filter_sql(filters)
        sql = f"SELECT scryfall_id FROM cards WHERE 1=1 {where_clause}"
        if limit is not None:
            sql += " LIMIT ?"
            params = [*params, limit]
        with connect(self.db_path) as conn:
            rows = conn.execute(sql, params).fetchall()
            return {row[0] for row in rows}

    def fetch_cards_for_embedding(self) -> list[dict[str, Any]]:
        """Return normalized card records formatted for semantic indexing."""

        with connect(self.db_path) as conn:
            rows = conn.execute(
                "SELECT scryfall_id, name, type_line, oracle_text, keywords, flavor_text, search_text, colors, color_identity, rarity, set_code, has_image FROM cards ORDER BY name"
            ).fetchall()
        records: list[dict[str, Any]] = []
        for row in rows:
            records.append(
                {
                    "scryfall_id": row["scryfall_id"],
                    "name": row["name"],
                    "type_line": row["type_line"],
                    "oracle_text": row["oracle_text"],
                    "keywords": coerce_json_list(row["keywords"]),
                    "flavor_text": row["flavor_text"],
                    "search_text": row["search_text"],
                    "colors": coerce_json_list(row["colors"]),
                    "color_identity": coerce_json_list(row["color_identity"]),
                    "rarity": row["rarity"],
                    "set_code": row["set_code"],
                    "has_image": bool(row["has_image"]),
                }
            )
        return records

    def fetch_images_for_embedding(
        self,
        *,
        image_version: str,
        set_codes: list[str] | None = None,
    ) -> list[dict[str, Any]]:
        """Return image records and card metadata eligible for image indexing."""

        sql = """
            SELECT
                images.image_id,
                images.card_id,
                images.face_index,
                images.image_version,
                images.local_path,
                images.status,
                images.downloaded_at,
                cards.oracle_id,
                cards.name,
                cards.set_code,
                cards.has_image
            FROM images
            JOIN cards ON cards.scryfall_id = images.card_id
            WHERE images.image_version = ?
        """
        params: list[Any] = [image_version]
        if set_codes:
            placeholders = ", ".join("?" for _ in set_codes)
            sql += f" AND cards.set_code IN ({placeholders})"
            params.extend(set_codes)
        sql += " ORDER BY cards.name, images.face_index, images.image_id"

        with connect(self.db_path) as conn:
            rows = conn.execute(sql, params).fetchall()

        records: list[dict[str, Any]] = []
        for row in rows:
            records.append(
                {
                    "image_id": row["image_id"],
                    "card_id": row["card_id"],
                    "face_index": row["face_index"],
                    "image_version": row["image_version"],
                    "local_path": row["local_path"],
                    "status": row["status"],
                    "downloaded_at": row["downloaded_at"],
                    "oracle_id": row["oracle_id"],
                    "name": row["name"],
                    "set_code": row["set_code"],
                    "has_image": bool(row["has_image"]),
                }
            )
        return records

    def fetch_image_embedding_source_stats(
        self,
        *,
        image_version: str,
        set_codes: list[str] | None = None,
    ) -> dict[str, Any]:
        """Return count and latest download timestamp for cached image embeddings."""

        sql = """
            SELECT COUNT(*) AS cached_count, MAX(downloaded_at) AS latest_downloaded_at
            FROM images
            JOIN cards ON cards.scryfall_id = images.card_id
            WHERE images.image_version = ?
              AND images.status = 'downloaded'
              AND images.local_path IS NOT NULL
              AND images.local_path != ''
        """
        params: list[Any] = [image_version]
        if set_codes:
            placeholders = ", ".join("?" for _ in set_codes)
            sql += f" AND cards.set_code IN ({placeholders})"
            params.extend(set_codes)

        with connect(self.db_path) as conn:
            row = conn.execute(sql, params).fetchone()
        return {
            "cached_count": int(row["cached_count"] or 0),
            "latest_downloaded_at": row["latest_downloaded_at"],
        }

    def fetch_images_to_cache(
        self,
        *,
        image_version: str,
        only_missing: bool,
        limit: int | None = None,
        set_codes: list[str] | None = None,
    ) -> list[sqlite3.Row]:
        """Return image rows that are eligible for local caching."""

        sql = """
            SELECT images.*
            FROM images
            JOIN cards ON cards.scryfall_id = images.card_id
            WHERE images.image_version = ?
        """
        params: list[Any] = [image_version]
        if set_codes:
            placeholders = ", ".join("?" for _ in set_codes)
            sql += f" AND cards.set_code IN ({placeholders})"
            params.extend(set_codes)
        if only_missing:
            sql += " AND (images.local_path IS NULL OR images.status != 'downloaded')"
        sql += " ORDER BY cards.set_code, images.card_id, images.face_index"
        if limit is not None:
            sql += " LIMIT ?"
            params.append(limit)
        with connect(self.db_path) as conn:
            return conn.execute(sql, params).fetchall()

    def mark_image_downloaded(
        self, image_id: str, *, local_path: str, status: str, downloaded_at: str
    ) -> None:
        """Persist the local path and timestamp for a downloaded image."""

        with connect(self.db_path) as conn:
            conn.execute(
                "UPDATE images SET local_path = ?, status = ?, downloaded_at = ? WHERE image_id = ?",
                (local_path, status, downloaded_at, image_id),
            )
            conn.commit()

    def mark_image_failed(self, image_id: str, *, status: str) -> None:
        """Mark an image row as failed or unavailable for download."""

        with connect(self.db_path) as conn:
            conn.execute("UPDATE images SET status = ? WHERE image_id = ?", (status, image_id))
            conn.commit()

    def mark_images_downloaded_bulk(
        self,
        rows: Iterable[tuple[str, str, str, str]],
    ) -> None:
        """Persist many downloaded-image updates in one transaction."""

        materialized = list(rows)
        if not materialized:
            return
        with connect(self.db_path) as conn:
            conn.executemany(
                "UPDATE images SET local_path = ?, status = ?, downloaded_at = ? WHERE image_id = ?",
                materialized,
            )
            conn.commit()

    def mark_images_failed_bulk(self, rows: Iterable[tuple[str, str]]) -> None:
        """Persist many failed-image updates in one transaction."""

        materialized = list(rows)
        if not materialized:
            return
        with connect(self.db_path) as conn:
            conn.executemany(
                "UPDATE images SET status = ? WHERE image_id = ?",
                materialized,
            )
            conn.commit()
            conn.commit()

    def upsert_tags(self, tag_type: str, tag_rows: Iterable[tuple[str, str, str]]) -> int:
        """Insert or replace art or oracle tag rows for existing cards."""

        table = "art_tags" if tag_type == "art" else "oracle_tags"
        inserted = 0
        with connect(self.db_path) as conn:
            for card_id, tag, source in tag_rows:
                conn.execute(
                    f"INSERT OR REPLACE INTO {table} (card_id, tag, source) VALUES (?, ?, ?)",
                    (card_id, tag.lower(), source),
                )
                inserted += 1
            conn.commit()
        return inserted

    def fetch_cards_by_tag(self, tag_type: str, tag: str, limit: int = 20) -> list[CardRecord]:
        """Return cards whose stored tags match the requested value."""

        table = "art_tags" if tag_type == "art" else "oracle_tags"
        sql = f"""
            SELECT cards.*
            FROM {table}
            JOIN cards ON cards.scryfall_id = {table}.card_id
            WHERE {table}.tag = ?
            ORDER BY cards.name
            LIMIT ?
        """
        with connect(self.db_path) as conn:
            rows = conn.execute(sql, (tag.lower(), limit)).fetchall()
            return [row_to_card(row) for row in rows]

    def fetch_image_cache_summary(
        self,
        *,
        set_codes: list[str] | None = None,
        image_versions: tuple[str, ...] = ("normal", "art_crop"),
    ) -> dict[str, Any]:
        """Return coverage counts for a selected image-corpus scope."""

        card_where = ""
        card_params: list[Any] = []
        if set_codes:
            placeholders = ", ".join("?" for _ in set_codes)
            card_where = f" WHERE set_code IN ({placeholders})"
            card_params.extend(set_codes)

        with connect(self.db_path) as conn:
            total_cards = conn.execute(
                f"SELECT COUNT(*) FROM cards{card_where}",
                card_params,
            ).fetchone()[0]

            counts: dict[str, int] = {version: 0 for version in image_versions}
            for version in image_versions:
                version_sql = """
                    SELECT COUNT(DISTINCT images.card_id)
                    FROM images
                    JOIN cards ON cards.scryfall_id = images.card_id
                    WHERE images.image_version = ?
                      AND images.status = 'downloaded'
                      AND images.local_path IS NOT NULL
                """
                params = [version]
                if set_codes:
                    placeholders = ", ".join("?" for _ in set_codes)
                    version_sql += f" AND cards.set_code IN ({placeholders})"
                    params.extend(set_codes)
                counts[version] = conn.execute(version_sql, params).fetchone()[0]

        return {
            "set_codes": list(set_codes or []),
            "total_cards": int(total_cards),
            "cached_cards_by_version": counts,
        }

    def fetch_preferred_image_paths(
        self,
        card_ids: list[str],
        preferred_versions: tuple[str, ...] = ("normal", "art_crop"),
    ) -> dict[str, str]:
        """Return one preferred cached local image path for each requested card.

        The method only returns rows whose image file has already been downloaded and
        whose ``local_path`` is present in the SQLite cache table.
        """

        if not card_ids:
            return {}

        placeholders = ", ".join("?" for _ in card_ids)
        version_case = " ".join(
            f"WHEN image_version = ? THEN {index}"
            for index, _ in enumerate(preferred_versions, start=1)
        )
        sql = f"""
            SELECT card_id, local_path
            FROM (
                SELECT
                    card_id,
                    local_path,
                    ROW_NUMBER() OVER (
                        PARTITION BY card_id
                        ORDER BY CASE {version_case} ELSE 999 END, face_index, image_id
                    ) AS image_rank
                FROM images
                WHERE card_id IN ({placeholders})
                  AND status = 'downloaded'
                  AND local_path IS NOT NULL
            ) ranked
            WHERE image_rank = 1
        """
        params: list[Any] = list(preferred_versions) + card_ids
        with connect(self.db_path) as conn:
            rows = conn.execute(sql, params).fetchall()
            return {
                row["card_id"]: row["local_path"]
                for row in rows
                if row["local_path"]
            }


def lexical_score(rank: float | None) -> float:
    """Convert SQLite BM25 ranks into a bounded higher-is-better score."""

    if rank is None:
        return 0.0
    safe = max(float(rank), 0.0)
    return 1.0 / (1.0 + safe)


def _scoped_fts_query(query: str, *, columns: tuple[str, ...] | None = None) -> str:
    """Scope one FTS query to specific indexed columns when requested."""

    if not columns:
        return query
    normalized_columns = [column for column in columns if column in {"name", "oracle_text", "type_line", "search_text"}]
    if not normalized_columns:
        return query
    scoped_terms = [f"{column} : ({query})" for column in normalized_columns]
    if len(scoped_terms) == 1:
        return scoped_terms[0]
    return "(" + " OR ".join(scoped_terms) + ")"


def build_filter_sql(filters: dict[str, Any] | None) -> tuple[str, list[Any]]:
    """Translate structured filter arguments into a SQL WHERE clause.

    The ``has_image`` filter means a card has at least one cached local image row in the
    ``images`` table, not merely that upstream card metadata advertises image availability.
    """

    if not filters:
        return "", []
    clauses: list[str] = []
    params: list[Any] = []

    if colors := filters.get("colors"):
        for color in colors:
            clauses.append("AND colors LIKE ?")
            params.append(f'%"{color}"%')

    if color_identity := filters.get("color_identity"):
        for color in color_identity:
            clauses.append("AND color_identity LIKE ?")
            params.append(f'%"{color}"%')

    if filters.get("cmc_min") is not None:
        clauses.append("AND cmc >= ?")
        params.append(filters["cmc_min"])
    if filters.get("cmc_max") is not None:
        clauses.append("AND cmc <= ?")
        params.append(filters["cmc_max"])

    if types := filters.get("types"):
        for item in types:
            clauses.append("AND type_line LIKE ? COLLATE NOCASE")
            params.append(f"%{item}%")

    if subtypes := filters.get("subtypes"):
        for item in subtypes:
            clauses.append("AND type_line LIKE ? COLLATE NOCASE")
            params.append(f"%{item}%")

    if rarity := filters.get("rarity"):
        clauses.append("AND rarity = ?")
        params.append(rarity)

    if set_codes := filters.get("set_codes"):
        placeholders = ", ".join("?" for _ in set_codes)
        clauses.append(f"AND set_code IN ({placeholders})")
        params.extend(set_codes)
    elif set_code := filters.get("set_code"):
        clauses.append("AND set_code = ?")
        params.append(set_code)

    if legality_format := filters.get("legality_format"):
        clauses.append("AND legalities LIKE ?")
        params.append(f'%"{legality_format}": "legal"%')

    if filters.get("has_image") is not None:
        has_cached_image = bool(filters["has_image"])
        image_exists_sql = (
            "EXISTS ("
            "SELECT 1 FROM images "
            "WHERE images.card_id = cards.scryfall_id "
            "AND images.status = 'downloaded' "
            "AND images.local_path IS NOT NULL "
            "AND images.local_path != ''"
            ")"
        )
        clauses.append(f"AND {image_exists_sql}" if has_cached_image else f"AND NOT {image_exists_sql}")

    if keywords := filters.get("keywords"):
        for keyword in keywords:
            clauses.append("AND keywords LIKE ? COLLATE NOCASE")
            params.append(f"%{keyword}%")

    return " " + " ".join(clauses), params


def row_to_card(row: sqlite3.Row) -> CardRecord:
    """Convert a SQLite row into the public ``CardRecord`` dataclass."""

    return CardRecord(
        scryfall_id=row["scryfall_id"],
        oracle_id=row["oracle_id"],
        name=row["name"],
        mana_cost=row["mana_cost"],
        cmc=row["cmc"],
        type_line=row["type_line"],
        oracle_text=row["oracle_text"],
        colors=coerce_json_list(row["colors"]),
        color_identity=coerce_json_list(row["color_identity"]),
        keywords=coerce_json_list(row["keywords"]),
        legalities=coerce_json_dict(row["legalities"]),
        set_code=row["set_code"],
        collector_number=row["collector_number"],
        rarity=row["rarity"],
        layout=row["layout"],
        image_status=row["image_status"],
        released_at=row["released_at"],
        flavor_text=row["flavor_text"],
        has_image=bool(row["has_image"]),
        metadata=coerce_json_dict(row["metadata_json"]),
    )
