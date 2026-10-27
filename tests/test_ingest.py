import gzip
import json
import tempfile
import unittest
from io import StringIO
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from mtg_card_intel.config import Settings, configure_settings
from mtg_card_intel.ingest import (
    cache_image_corpus,
    cache_images,
    get_image_cache_summary,
    sync_bulk_data,
)
from mtg_card_intel.storage import SQLiteStore, connect

SAMPLE_CARD = {
    "id": "card-1",
    "oracle_id": "oracle-1",
    "name": "Lightning Bolt",
    "mana_cost": "{R}",
    "cmc": 1,
    "type_line": "Instant",
    "oracle_text": "Lightning Bolt deals 3 damage to any target.",
    "colors": ["R"],
    "color_identity": ["R"],
    "keywords": [],
    "legalities": {"modern": "legal", "commander": "legal"},
    "set": "lea",
    "collector_number": "161",
    "rarity": "common",
    "layout": "normal",
    "image_status": "highres_scan",
    "released_at": "1993-08-05",
    "flavor_text": "The sparkmage shrieked, calling on the rage of the storms.",
    "image_uris": {
        "small": "https://example.invalid/lightning-bolt-small.jpg",
        "normal": "https://example.invalid/lightning-bolt-normal.jpg",
        "art_crop": "https://example.invalid/lightning-bolt-art.jpg",
    },
}

MULTIFACE_CARD = {
    "id": "card-2",
    "oracle_id": "oracle-2",
    "name": "Fire // Ice",
    "mana_cost": None,
    "cmc": 2,
    "type_line": "Instant",
    "oracle_text": None,
    "colors": ["R", "U"],
    "color_identity": ["R", "U"],
    "keywords": [],
    "legalities": {"modern": "legal"},
    "set": "apc",
    "collector_number": "128",
    "rarity": "uncommon",
    "layout": "split",
    "image_status": "highres_scan",
    "released_at": "2001-06-04",
    "card_faces": [
        {
            "name": "Fire",
            "mana_cost": "{1}{R}",
            "type_line": "Instant",
            "oracle_text": "Fire deals 2 damage divided as you choose among one or two targets.",
            "image_uris": {
                "normal": "https://example.invalid/fire-face-normal.jpg",
                "art_crop": "https://example.invalid/fire-face-art.jpg",
            },
        },
        {
            "name": "Ice",
            "mana_cost": "{1}{U}",
            "type_line": "Instant",
            "oracle_text": "Tap target permanent. Draw a card.",
            "image_uris": {
                "normal": "https://example.invalid/ice-face-normal.jpg",
                "art_crop": "https://example.invalid/ice-face-art.jpg",
            },
        },
    ],
}


class IngestTests(unittest.TestCase):
    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        base = Path(self.tempdir.name)
        configure_settings(
            Settings(
                data_dir=base / "data",
                raw_dir=base / "data" / "raw",
                images_dir=base / "data" / "images",
                chroma_dir=base / "data" / "chroma",
                database_path=base / "data" / "mtg.sqlite3",
                benchmark_path=base / "data" / "benchmarks" / "example_queries.json",
            )
        )
        self.settings = configure_settings.__globals__["_SETTINGS"]

    def tearDown(self):
        self.tempdir.cleanup()

    def _write_bulk_file(self):
        path = self.settings.raw_dir / "default_cards.jsonl.gz"
        path.parent.mkdir(parents=True, exist_ok=True)
        with gzip.open(path, "wt", encoding="utf-8") as handle:
            handle.write(json.dumps(SAMPLE_CARD) + "\n")
            handle.write(json.dumps(MULTIFACE_CARD) + "\n")
        return path

    def test_sync_bulk_data_imports_cards_and_faces(self):
        bulk_path = self._write_bulk_file()
        manifest = {
            "data": [
                {
                    "type": "default_cards",
                    "updated_at": "2026-10-26T00:00:00Z",
                    "download_uri": "https://example.invalid/default_cards.jsonl.gz",
                    "content_type": "application/gzip",
                }
            ]
        }

        with (
            patch("mtg_card_intel.ingest.fetch_bulk_manifest", return_value=manifest),
            patch("mtg_card_intel.ingest.download_bulk_file", return_value=bulk_path),
        ):
            report = sync_bulk_data()

        self.assertEqual(report.row_count, 2)
        store = SQLiteStore(self.settings.database_path)
        with connect(self.settings.database_path) as conn:
            card_count = conn.execute("SELECT COUNT(*) FROM cards").fetchone()[0]
            face_count = conn.execute("SELECT COUNT(*) FROM card_faces").fetchone()[0]
            image_count = conn.execute("SELECT COUNT(*) FROM images").fetchone()[0]
            sync_count = conn.execute(
                "SELECT COUNT(*) FROM bulk_sync_runs WHERE status = 'completed'"
            ).fetchone()[0]
        self.assertEqual(card_count, 2)
        self.assertEqual(face_count, 2)
        self.assertGreaterEqual(image_count, 5)
        self.assertEqual(sync_count, 1)
        self.assertIsNotNone(store.fetch_card_by_name("Lightning Bolt"))
        self.assertFalse(report.downloaded)
        self.assertTrue(report.rebuilt_database)
        self.assertTrue(report.semantic_index_stale)
        with connect(self.settings.database_path) as conn:
            image_versions = {
                row[0] for row in conn.execute("SELECT DISTINCT image_version FROM images")
            }
        self.assertEqual(image_versions, {"art_crop", "normal"})

    def test_sync_bulk_data_skips_when_manifest_unchanged(self):
        bulk_path = self._write_bulk_file()
        manifest = {
            "data": [
                {
                    "type": "default_cards",
                    "updated_at": "2026-10-26T00:00:00Z",
                    "download_uri": "https://example.invalid/default_cards.jsonl.gz",
                    "content_type": "application/gzip",
                }
            ]
        }

        with (
            patch("mtg_card_intel.ingest.fetch_bulk_manifest", return_value=manifest),
            patch("mtg_card_intel.ingest.download_bulk_file", return_value=bulk_path),
        ):
            first = sync_bulk_data()
            second = sync_bulk_data()

        self.assertFalse(first.skipped)
        self.assertTrue(second.skipped)
        self.assertEqual(second.row_count, 2)

    def test_sync_bulk_data_prefers_local_bulk_even_when_remote_is_newer(self):
        self._write_bulk_file()
        older_manifest = {
            "data": [
                {
                    "type": "default_cards",
                    "updated_at": "2026-10-26T00:00:00Z",
                    "download_uri": "https://example.invalid/default_cards_v1.jsonl.gz",
                    "content_type": "application/gzip",
                }
            ]
        }
        newer_manifest = {
            "data": [
                {
                    "type": "default_cards",
                    "updated_at": "2026-10-27T00:00:00Z",
                    "download_uri": "https://example.invalid/default_cards_v2.jsonl.gz",
                    "content_type": "application/gzip",
                }
            ]
        }

        with patch("mtg_card_intel.ingest.fetch_bulk_manifest", return_value=older_manifest):
            first = sync_bulk_data(verbose=False)

        with (
            patch("mtg_card_intel.ingest.fetch_bulk_manifest", return_value=newer_manifest),
            patch("mtg_card_intel.ingest.download_bulk_file") as download_mock,
        ):
            second = sync_bulk_data(verbose=False)

        self.assertFalse(first.skipped)
        self.assertTrue(second.skipped)
        download_mock.assert_not_called()
        self.assertIn("database already synced", second.message.lower())

    def test_sync_bulk_data_force_download_redownloads_local_bulk(self):
        bulk_path = self._write_bulk_file()
        manifest = {
            "data": [
                {
                    "type": "default_cards",
                    "updated_at": "2026-10-26T00:00:00Z",
                    "download_uri": "https://example.invalid/default_cards.jsonl.gz",
                    "content_type": "application/gzip",
                }
            ]
        }

        with patch("mtg_card_intel.ingest.fetch_bulk_manifest", return_value=manifest):
            sync_bulk_data(verbose=False)

        with (
            patch("mtg_card_intel.ingest.fetch_bulk_manifest", return_value=manifest),
            patch(
                "mtg_card_intel.ingest.download_bulk_file", return_value=bulk_path
            ) as download_mock,
        ):
            report = sync_bulk_data(force_download=True, verbose=False)

        download_mock.assert_called_once()
        self.assertFalse(report.skipped)
        self.assertTrue(report.downloaded)
        self.assertTrue(report.rebuilt_database)

    def test_sync_bulk_data_verbose_logs_progress(self):
        self._write_bulk_file()
        manifest = {
            "data": [
                {
                    "type": "default_cards",
                    "updated_at": "2026-10-26T00:00:00Z",
                    "download_uri": "https://example.invalid/default_cards.jsonl.gz",
                    "content_type": "application/gzip",
                }
            ]
        }

        output = StringIO()
        with (
            patch("mtg_card_intel.ingest.fetch_bulk_manifest", return_value=manifest),
            patch("sys.stdout", new=output),
        ):
            sync_bulk_data(verbose=True)

        text = output.getvalue()
        self.assertIn("Bulk is already in the local cache", text)
        self.assertIn("Streaming and normalizing cards", text)
        self.assertIn("Semantic index marked as stale", text)

    def test_cache_images_updates_local_paths(self):
        bulk_path = self._write_bulk_file()
        manifest = {
            "data": [
                {
                    "type": "default_cards",
                    "updated_at": "2026-10-26T00:00:00Z",
                    "download_uri": "https://example.invalid/default_cards.jsonl.gz",
                    "content_type": "application/gzip",
                }
            ]
        }

        with (
            patch("mtg_card_intel.ingest.fetch_bulk_manifest", return_value=manifest),
            patch("mtg_card_intel.ingest.download_bulk_file", return_value=bulk_path),
        ):
            sync_bulk_data()

        with connect(self.settings.database_path) as conn:
            conn.execute(
                "UPDATE images SET remote_url = remote_url || '?1783948679' WHERE image_version = 'art_crop'"
            )
            conn.commit()

        def fake_download(url, destination, settings):
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes(b"binary-image")

        with patch("mtg_card_intel.ingest._download_binary", side_effect=fake_download):
            report = cache_images(limit=2)

        self.assertEqual(report.requested, 2)
        self.assertEqual(report.downloaded, 2)
        with connect(self.settings.database_path) as conn:
            downloaded = conn.execute(
                "SELECT COUNT(*) FROM images WHERE status = 'downloaded'"
            ).fetchone()[0]
            local_paths = [
                row[0]
                for row in conn.execute(
                    "SELECT local_path FROM images WHERE status = 'downloaded' ORDER BY image_id LIMIT 2"
                ).fetchall()
            ]
            run_count = conn.execute(
                "SELECT COUNT(*) FROM image_cache_runs WHERE status = 'completed'"
            ).fetchone()[0]
        self.assertEqual(downloaded, 2)
        self.assertTrue(all("?" not in path for path in local_paths))
        self.assertEqual(run_count, 1)

    def test_cache_images_respects_set_scope(self):
        bulk_path = self._write_bulk_file()
        manifest = {
            "data": [
                {
                    "type": "default_cards",
                    "updated_at": "2026-10-26T00:00:00Z",
                    "download_uri": "https://example.invalid/default_cards.jsonl.gz",
                    "content_type": "application/gzip",
                }
            ]
        }

        with (
            patch("mtg_card_intel.ingest.fetch_bulk_manifest", return_value=manifest),
            patch("mtg_card_intel.ingest.download_bulk_file", return_value=bulk_path),
        ):
            sync_bulk_data()

        def fake_download(url, destination, settings):
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes(b"binary-image")

        with patch("mtg_card_intel.ingest._download_binary", side_effect=fake_download):
            report = cache_images(image_version="normal", set_codes=["LEA"], verbose=False)

        self.assertEqual(report.requested, 1)
        self.assertEqual(report.downloaded, 1)
        with connect(self.settings.database_path) as conn:
            downloaded_cards = conn.execute(
                "SELECT DISTINCT card_id FROM images WHERE status = 'downloaded'"
            ).fetchall()
            run_row = conn.execute(
                "SELECT set_scope, image_versions FROM image_cache_runs ORDER BY id DESC LIMIT 1"
            ).fetchone()
        self.assertEqual([row[0] for row in downloaded_cards], ["card-1"])
        self.assertEqual(json.loads(run_row["set_scope"]), ["lea"])
        self.assertEqual(json.loads(run_row["image_versions"]), ["normal"])

    def test_cache_image_corpus_caches_both_versions_and_records_run(self):
        bulk_path = self._write_bulk_file()
        manifest = {
            "data": [
                {
                    "type": "default_cards",
                    "updated_at": "2026-10-26T00:00:00Z",
                    "download_uri": "https://example.invalid/default_cards.jsonl.gz",
                    "content_type": "application/gzip",
                }
            ]
        }

        with (
            patch("mtg_card_intel.ingest.fetch_bulk_manifest", return_value=manifest),
            patch("mtg_card_intel.ingest.download_bulk_file", return_value=bulk_path),
        ):
            sync_bulk_data()

        def fake_download(url, destination, settings):
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes(b"binary-image")

        with patch("mtg_card_intel.ingest._download_binary", side_effect=fake_download):
            reports = cache_image_corpus(set_codes=["LEA"], verbose=False)

        self.assertEqual(set(reports), {"normal", "art_crop"})
        self.assertEqual(reports["normal"].requested, 1)
        self.assertEqual(reports["art_crop"].requested, 1)
        with connect(self.settings.database_path) as conn:
            run_row = conn.execute(
                "SELECT image_versions, set_scope, requested_count, downloaded_count, status "
                "FROM image_cache_runs ORDER BY id DESC LIMIT 1"
            ).fetchone()
        self.assertEqual(json.loads(run_row["image_versions"]), ["normal", "art_crop"])
        self.assertEqual(json.loads(run_row["set_scope"]), ["lea"])
        self.assertEqual(run_row["requested_count"], 2)
        self.assertEqual(run_row["downloaded_count"], 2)
        self.assertEqual(run_row["status"], "completed")

    def test_get_image_cache_summary_reports_scoped_counts(self):
        bulk_path = self._write_bulk_file()
        manifest = {
            "data": [
                {
                    "type": "default_cards",
                    "updated_at": "2026-10-26T00:00:00Z",
                    "download_uri": "https://example.invalid/default_cards.jsonl.gz",
                    "content_type": "application/gzip",
                }
            ]
        }

        with (
            patch("mtg_card_intel.ingest.fetch_bulk_manifest", return_value=manifest),
            patch("mtg_card_intel.ingest.download_bulk_file", return_value=bulk_path),
        ):
            sync_bulk_data()

        def fake_download(url, destination, settings):
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes(b"binary-image")

        with patch("mtg_card_intel.ingest._download_binary", side_effect=fake_download):
            cache_images(image_version="normal", set_codes=["LEA"], verbose=False)

        summary = get_image_cache_summary(set_codes=["LEA"])
        self.assertEqual(summary.set_codes, ["lea"])
        self.assertEqual(summary.total_cards, 1)
        self.assertEqual(summary.cached_cards_by_version["normal"], 1)
        self.assertEqual(summary.cached_cards_by_version["art_crop"], 0)

    def test_cache_images_verbose_logs_progress(self):
        self._write_bulk_file()
        manifest = {
            "data": [
                {
                    "type": "default_cards",
                    "updated_at": "2026-10-26T00:00:00Z",
                    "download_uri": "https://example.invalid/default_cards.jsonl.gz",
                    "content_type": "application/gzip",
                }
            ]
        }

        with patch("mtg_card_intel.ingest.fetch_bulk_manifest", return_value=manifest):
            sync_bulk_data(verbose=False)

        def fake_download(url, destination, settings):
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes(b"binary-image")

        output = StringIO()
        with (
            patch("mtg_card_intel.ingest._download_binary", side_effect=fake_download),
            redirect_stdout(output),
        ):
            report = cache_images(limit=2, verbose=True)

        self.assertEqual(report.downloaded, 2)
        text = output.getvalue()
        self.assertIn("Caching image_version='art_crop'", text)
        self.assertIn("Processed 2/2 images", text)
        self.assertIn("Image cache completed", text)


if __name__ == "__main__":
    unittest.main()
