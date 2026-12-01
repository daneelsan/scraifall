import unittest
import json
from unittest.mock import patch

from mtg_card_intel.cli import build_parser, main
from mtg_card_intel.types import ImageCacheReport, IndexReport, SyncReport


class CliTests(unittest.TestCase):
    def test_parser_without_command(self):
        parser = build_parser()
        args = parser.parse_args([])

        self.assertIsNone(args.command)

    def test_parser_sync_command(self):
        parser = build_parser()
        args = parser.parse_args(["sync", "--force-download", "--rebuild-db"])

        self.assertEqual(args.command, "sync")
        self.assertTrue(args.force_download)
        self.assertTrue(args.rebuild_db)

    def test_parser_nested_commands(self):
        parser = build_parser()

        text_args = parser.parse_args(["index", "text", "--rebuild"])
        image_args = parser.parse_args(["setup", "image-search", "--sets", "LEA,DOM"])
        config_args = parser.parse_args(["config", "image-scope", "--sets", "LEA,DOM"])

        self.assertEqual(text_args.command, "index")
        self.assertEqual(text_args.index_command, "text")
        self.assertTrue(text_args.rebuild)
        self.assertEqual(image_args.command, "setup")
        self.assertEqual(image_args.setup_command, "image-search")
        self.assertEqual(image_args.sets, "LEA,DOM")
        self.assertEqual(config_args.command, "config")
        self.assertEqual(config_args.config_command, "image-scope")
        self.assertEqual(config_args.sets, "LEA,DOM")

    def test_main_without_command_returns_zero(self):
        result = main([])
        self.assertEqual(result, 0)

    def test_sync_command_calls_sync_bulk_data(self):
        with patch("mtg_card_intel.cli.sync_bulk_data") as sync_mock:
            sync_mock.return_value = SyncReport(
                bulk_type="default_cards",
                status="completed",
                row_count=123,
                downloaded=False,
                rebuilt_database=True,
            )

            result = main(["sync", "--force-download", "--rebuild-db"])

        self.assertEqual(result, 0)
        sync_mock.assert_called_once_with(
            force_download=True,
            rebuild_db=True,
            verbose=True,
        )

    def test_cache_images_single_version(self):
        with (
            patch("mtg_card_intel.cli.cache_images") as image_mock,
            patch("mtg_card_intel.cli._print_image_cache_status") as cache_status_mock,
        ):
            image_mock.return_value = ImageCacheReport(
                requested=10,
                downloaded=4,
                skipped=6,
                failed=0,
                image_version="normal",
            )

            result = main(["cache-images", "--sets", "LEA,DOM", "--image-version", "normal"])

        self.assertEqual(result, 0)
        image_mock.assert_called_once_with(
            image_version="normal",
            limit=None,
            only_missing=True,
            verbose=True,
            set_codes=["lea", "dom"],
            max_workers=8,
            commit_batch_size=100,
        )
        cache_status_mock.assert_called_once_with(["lea", "dom"])

    def test_cache_images_corpus(self):
        with (
            patch("mtg_card_intel.cli.cache_image_corpus") as corpus_mock,
            patch("mtg_card_intel.cli._print_image_cache_status") as cache_status_mock,
        ):
            corpus_mock.return_value = {
                "normal": ImageCacheReport(3, 3, 0, 0, "normal"),
                "art_crop": ImageCacheReport(3, 2, 1, 0, "art_crop"),
            }

            result = main(["cache-images", "--corpus", "--sets", "LEA,DOM"])

        self.assertEqual(result, 0)
        corpus_mock.assert_called_once_with(
            set_codes=["lea", "dom"],
            only_missing=True,
            verbose=True,
            max_workers=8,
            commit_batch_size=100,
        )
        cache_status_mock.assert_called_once_with(["lea", "dom"])

    def test_index_text_ensure(self):
        with patch("mtg_card_intel.cli.ensure_text_index") as ensure_mock:
            ensure_mock.return_value = IndexReport(
                provider="local",
                collection_name="text_cards",
                indexed_count=123,
                rebuilt=False,
            )

            result = main(["index", "text", "--ensure"])

        self.assertEqual(result, 0)
        ensure_mock.assert_called_once_with(verbose=True)

    def test_index_text_rebuild(self):
        with patch("mtg_card_intel.cli.build_text_index") as rebuild_mock:
            rebuild_mock.return_value = IndexReport(
                provider="local",
                collection_name="text_cards",
                indexed_count=123,
                rebuilt=True,
            )

            result = main(["index", "text", "--rebuild"])

        self.assertEqual(result, 0)
        rebuild_mock.assert_called_once_with(rebuild=True, verbose=True)

    def test_index_images_ensure(self):
        with (
            patch("mtg_card_intel.cli.ensure_image_index") as ensure_mock,
            patch("mtg_card_intel.cli._print_image_index_status") as status_mock,
        ):
            ensure_mock.return_value = IndexReport(
                provider="openai/clip-vit-base-patch32",
                collection_name="art_images",
                indexed_count=42,
                rebuilt=False,
            )

            result = main(["index", "images", "--sets", "LEA,DOM", "--ensure"])

        self.assertEqual(result, 0)
        ensure_mock.assert_called_once_with(
            image_version="art_crop",
            set_codes=["lea", "dom"],
            verbose=True,
        )
        status_mock.assert_called_once_with(image_version="art_crop", set_codes=["lea", "dom"])

    def test_index_images_rebuild(self):
        with (
            patch("mtg_card_intel.cli.build_image_index") as rebuild_mock,
            patch("mtg_card_intel.cli._print_image_index_status") as status_mock,
        ):
            rebuild_mock.return_value = IndexReport(
                provider="openai/clip-vit-base-patch32",
                collection_name="art_images",
                indexed_count=42,
                rebuilt=True,
            )

            result = main(["index", "images", "--sets", "LEA,DOM", "--rebuild"])

        self.assertEqual(result, 0)
        rebuild_mock.assert_called_once_with(
            image_version="art_crop",
            set_codes=["lea", "dom"],
            rebuild=True,
            verbose=True,
        )
        status_mock.assert_called_once_with(image_version="art_crop", set_codes=["lea", "dom"])

    def test_status_command(self):
        with patch("mtg_card_intel.cli._print_status") as status_mock:
            result = main(["status", "--sets", "LEA,DOM", "--image-version", "art_crop"])

        self.assertEqual(result, 0)
        status_mock.assert_called_once_with(set_codes=["lea", "dom"], image_version="art_crop")

    def test_status_command_json(self):
        with (
            patch("mtg_card_intel.cli._status_payload") as payload_mock,
            patch("builtins.print") as print_mock,
        ):
            payload_mock.return_value = {
                "database": {"exists": True, "path": "data/mtg_cards.sqlite3", "total_cards": 123},
                "latest_sync": None,
                "text_index": {"status": "fresh"},
                "text_embedding_runtime": {"provider": "local"},
                "image_corpus": {"set_scope": ["lea"], "total_cards": 10},
                "image_index": {"status": "missing"},
                "image_embedding_runtime": {"provider": "local_image"},
                "project_root": "/tmp/project",
            }

            result = main(["status", "--sets", "LEA", "--json"])

        self.assertEqual(result, 0)
        payload_mock.assert_called_once_with(set_codes=["lea"], image_version="art_crop")
        print_mock.assert_called_once()
        rendered = print_mock.call_args.args[0]
        self.assertEqual(json.loads(rendered)["database"]["total_cards"], 123)

    def test_setup_web_only_syncs(self):
        with (
            patch("mtg_card_intel.cli.sync_bulk_data") as sync_mock,
            patch("mtg_card_intel.cli.ensure_text_index") as ensure_mock,
            patch("mtg_card_intel.cli.build_text_index") as rebuild_mock,
        ):
            sync_mock.return_value = SyncReport(
                bulk_type="default_cards",
                status="completed",
                row_count=123,
                downloaded=False,
                rebuilt_database=True,
            )

            result = main(["setup", "web"])

        self.assertEqual(result, 0)
        sync_mock.assert_called_once_with(
            force_download=False,
            rebuild_db=False,
            verbose=True,
        )
        ensure_mock.assert_not_called()
        rebuild_mock.assert_not_called()

    def test_setup_web_with_semantic(self):
        with (
            patch("mtg_card_intel.cli.sync_bulk_data") as sync_mock,
            patch("mtg_card_intel.cli.ensure_text_index") as ensure_mock,
        ):
            sync_mock.return_value = SyncReport(
                bulk_type="default_cards",
                status="completed",
                row_count=123,
                downloaded=False,
                rebuilt_database=True,
            )
            ensure_mock.return_value = IndexReport(
                provider="local",
                collection_name="text_cards",
                indexed_count=123,
                rebuilt=False,
            )

            result = main(["setup", "web", "--semantic"])

        self.assertEqual(result, 0)
        ensure_mock.assert_called_once_with(verbose=True)

    def test_setup_image_search_orchestrates_pipeline(self):
        with (
            patch("mtg_card_intel.cli.sync_bulk_data") as sync_mock,
            patch("mtg_card_intel.cli.cache_image_corpus") as corpus_mock,
            patch("mtg_card_intel.cli.ensure_image_index") as ensure_image_mock,
            patch("mtg_card_intel.cli.build_image_index") as rebuild_image_mock,
            patch("mtg_card_intel.cli._print_image_cache_status") as cache_status_mock,
            patch("mtg_card_intel.cli._print_image_index_status") as index_status_mock,
            patch("mtg_card_intel.cli.persist_default_image_sets") as persist_scope_mock,
        ):
            sync_mock.return_value = SyncReport(
                bulk_type="default_cards",
                status="completed",
                row_count=123,
                downloaded=False,
                rebuilt_database=True,
            )
            corpus_mock.return_value = {
                "normal": ImageCacheReport(3, 3, 0, 0, "normal"),
                "art_crop": ImageCacheReport(3, 2, 1, 0, "art_crop"),
            }
            ensure_image_mock.return_value = IndexReport(
                provider="openai/clip-vit-base-patch32",
                collection_name="art_images",
                indexed_count=42,
                rebuilt=False,
            )

            result = main(["setup", "image-search", "--sets", "LEA,DOM"])

        self.assertEqual(result, 0)
        sync_mock.assert_called_once_with(
            force_download=False,
            rebuild_db=False,
            verbose=True,
        )
        corpus_mock.assert_called_once_with(
            set_codes=["lea", "dom"],
            only_missing=True,
            verbose=True,
            max_workers=8,
            commit_batch_size=100,
        )
        rebuild_image_mock.assert_not_called()
        ensure_image_mock.assert_called_once_with(
            image_version="art_crop",
            set_codes=["lea", "dom"],
            verbose=True,
        )
        cache_status_mock.assert_called_once_with(["lea", "dom"])
        index_status_mock.assert_called_once_with(image_version="art_crop", set_codes=["lea", "dom"])
        persist_scope_mock.assert_called_once_with(["lea", "dom"])

    def test_setup_image_search_can_skip_sync_and_rebuild_index(self):
        with (
            patch("mtg_card_intel.cli.sync_bulk_data") as sync_mock,
            patch("mtg_card_intel.cli.cache_image_corpus") as corpus_mock,
            patch("mtg_card_intel.cli.ensure_image_index") as ensure_image_mock,
            patch("mtg_card_intel.cli.build_image_index") as rebuild_image_mock,
            patch("mtg_card_intel.cli._print_image_cache_status") as cache_status_mock,
            patch("mtg_card_intel.cli._print_image_index_status") as index_status_mock,
            patch("mtg_card_intel.cli.persist_default_image_sets") as persist_scope_mock,
        ):
            corpus_mock.return_value = {
                "normal": ImageCacheReport(3, 3, 0, 0, "normal"),
                "art_crop": ImageCacheReport(3, 2, 1, 0, "art_crop"),
            }
            rebuild_image_mock.return_value = IndexReport(
                provider="openai/clip-vit-base-patch32",
                collection_name="art_images",
                indexed_count=42,
                rebuilt=True,
            )

            result = main(
                [
                    "setup",
                    "image-search",
                    "--sets",
                    "LEA,DOM",
                    "--skip-sync",
                    "--rebuild-image-index",
                ]
            )

        self.assertEqual(result, 0)
        sync_mock.assert_not_called()
        ensure_image_mock.assert_not_called()
        rebuild_image_mock.assert_called_once_with(
            image_version="art_crop",
            set_codes=["lea", "dom"],
            rebuild=True,
            verbose=True,
        )
        cache_status_mock.assert_called_once_with(["lea", "dom"])
        index_status_mock.assert_called_once_with(image_version="art_crop", set_codes=["lea", "dom"])
        persist_scope_mock.assert_called_once_with(["lea", "dom"])

    def test_config_image_scope_persists_default_sets(self):
        with patch("mtg_card_intel.cli.persist_default_image_sets") as persist_scope_mock:
            result = main(["config", "image-scope", "--sets", "LEA,DOM"])

        self.assertEqual(result, 0)
        persist_scope_mock.assert_called_once_with(["lea", "dom"])

    def test_config_image_scope_can_clear_saved_scope(self):
        with patch("mtg_card_intel.cli.persist_default_image_sets") as persist_scope_mock:
            result = main(["config", "image-scope", "--clear"])

        self.assertEqual(result, 0)
        persist_scope_mock.assert_called_once_with([])

    def test_serve_runs_uvicorn(self):
        with patch("uvicorn.run") as uvicorn_run:
            result = main(["serve", "--reload", "--host", "0.0.0.0", "--port", "9000"])

        self.assertEqual(result, 0)
        uvicorn_run.assert_called_once_with(
            "mtg_card_intel.web.app:app",
            host="0.0.0.0",
            port=9000,
            reload=True,
        )
