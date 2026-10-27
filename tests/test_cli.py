import unittest
from unittest.mock import patch

from mtg_card_intel.cli import build_parser, main
from mtg_card_intel.types import ImageCacheReport, IndexReport, SyncReport


class CliTests(unittest.TestCase):
    def test_parser_defaults(self):
        parser = build_parser()
        args = parser.parse_args([])

        self.assertFalse(args.force_download)
        self.assertFalse(args.rebuild_db)
        self.assertFalse(args.semantic)
        self.assertFalse(args.rebuild_semantic)
        self.assertFalse(args.image_semantic)
        self.assertFalse(args.rebuild_image_semantic)
        self.assertFalse(args.cache_images)
        self.assertFalse(args.image_corpus)
        self.assertEqual(args.image_version, "normal")
        self.assertEqual(args.image_index_version, "art_crop")
        self.assertEqual(args.image_limit, 50)
        self.assertIsNone(args.image_sets)
        self.assertFalse(args.quiet)

    def test_main_minimal_setup(self):
        with patch("mtg_card_intel.cli.sync_bulk_data") as sync_mock:
            sync_mock.return_value = SyncReport(
                bulk_type="default_cards",
                status="completed",
                row_count=123,
                downloaded=False,
                rebuilt_database=True,
            )
            result = main([])

        self.assertEqual(result, 0)
        sync_mock.assert_called_once_with(
            force_download=False,
            rebuild_db=False,
            verbose=True,
        )

    def test_main_with_semantic_and_images(self):
        with (
            patch("mtg_card_intel.cli.sync_bulk_data") as sync_mock,
            patch("mtg_card_intel.cli.ensure_text_index") as index_mock,
            patch("mtg_card_intel.cli.build_text_index") as rebuild_mock,
            patch("mtg_card_intel.cli.cache_images") as image_mock,
            patch("mtg_card_intel.cli._print_image_cache_status") as cache_status_mock,
            patch("mtg_card_intel.cli._print_image_index_status") as index_status_mock,
        ):
            sync_mock.return_value = SyncReport(
                bulk_type="default_cards",
                status="completed",
                row_count=123,
                downloaded=True,
                rebuilt_database=True,
            )
            index_mock.return_value = IndexReport(
                provider="local",
                collection_name="text_cards",
                indexed_count=123,
                rebuilt=True,
            )
            image_mock.return_value = ImageCacheReport(
                requested=10,
                downloaded=5,
                skipped=5,
                failed=0,
                image_version="art_crop",
            )
            rebuild_mock.return_value = IndexReport(
                provider="local",
                collection_name="text_cards",
                indexed_count=123,
                rebuilt=True,
            )
            result = main(["--semantic", "--cache-images", "--image-version", "art_crop", "--image-limit", "10"])

        self.assertEqual(result, 0)
        index_mock.assert_called_once_with(verbose=True)
        rebuild_mock.assert_not_called()
        image_mock.assert_called_once_with(
            image_version="art_crop",
            limit=10,
            only_missing=True,
            verbose=True,
            set_codes=[],
        )
        cache_status_mock.assert_called_once_with([])
        index_status_mock.assert_called_once_with(image_version="art_crop", set_codes=[])

    def test_main_with_scoped_image_cache(self):
        with (
            patch("mtg_card_intel.cli.sync_bulk_data") as sync_mock,
            patch("mtg_card_intel.cli.cache_images") as image_mock,
            patch("mtg_card_intel.cli._print_image_cache_status") as cache_status_mock,
            patch("mtg_card_intel.cli._print_image_index_status") as index_status_mock,
        ):
            sync_mock.return_value = SyncReport(
                bulk_type="default_cards",
                status="completed",
                row_count=123,
                downloaded=False,
                rebuilt_database=True,
            )
            image_mock.return_value = ImageCacheReport(
                requested=10,
                downloaded=4,
                skipped=6,
                failed=0,
                image_version="normal",
            )

            result = main(
                ["--cache-images", "--image-version", "normal", "--image-sets", "LEA,LEB"]
            )

        self.assertEqual(result, 0)
        image_mock.assert_called_once_with(
            image_version="normal",
            limit=50,
            only_missing=True,
            verbose=True,
            set_codes=["lea", "leb"],
        )
        cache_status_mock.assert_called_once_with(["lea", "leb"])
        index_status_mock.assert_called_once_with(
            image_version="art_crop",
            set_codes=["lea", "leb"],
        )

    def test_main_with_image_corpus(self):
        with (
            patch("mtg_card_intel.cli.sync_bulk_data") as sync_mock,
            patch("mtg_card_intel.cli.cache_image_corpus") as corpus_mock,
            patch("mtg_card_intel.cli._print_image_cache_status") as cache_status_mock,
            patch("mtg_card_intel.cli._print_image_index_status") as index_status_mock,
        ):
            sync_mock.return_value = SyncReport(
                bulk_type="default_cards",
                status="completed",
                row_count=123,
                downloaded=False,
                rebuilt_database=True,
            )
            corpus_mock.return_value = {
                "normal": ImageCacheReport(
                    requested=3,
                    downloaded=3,
                    skipped=0,
                    failed=0,
                    image_version="normal",
                ),
                "art_crop": ImageCacheReport(
                    requested=3,
                    downloaded=2,
                    skipped=1,
                    failed=0,
                    image_version="art_crop",
                ),
            }

            result = main(["--image-corpus", "--image-sets", "LEA,LEB"])

        self.assertEqual(result, 0)
        corpus_mock.assert_called_once_with(
            set_codes=["lea", "leb"],
            only_missing=True,
            verbose=True,
        )
        cache_status_mock.assert_called_once_with(["lea", "leb"])
        index_status_mock.assert_called_once_with(
            image_version="art_crop",
            set_codes=["lea", "leb"],
        )

    def test_main_with_rebuild_semantic(self):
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
            rebuild_mock.return_value = IndexReport(
                provider="local",
                collection_name="text_cards",
                indexed_count=123,
                rebuilt=True,
            )

            result = main(["--rebuild-semantic"])

        self.assertEqual(result, 0)
        ensure_mock.assert_not_called()
        rebuild_mock.assert_called_once_with(rebuild=True, verbose=True)

    def test_main_with_image_semantic(self):
        with (
            patch("mtg_card_intel.cli.sync_bulk_data") as sync_mock,
            patch("mtg_card_intel.cli.ensure_image_index") as ensure_image_mock,
            patch("mtg_card_intel.cli.build_image_index") as build_image_mock,
            patch("mtg_card_intel.cli._print_image_cache_status") as cache_status_mock,
            patch("mtg_card_intel.cli._print_image_index_status") as index_status_mock,
        ):
            sync_mock.return_value = SyncReport(
                bulk_type="default_cards",
                status="completed",
                row_count=123,
                downloaded=False,
                rebuilt_database=True,
            )
            ensure_image_mock.return_value = IndexReport(
                provider="openai/clip-vit-base-patch32",
                collection_name="art_images",
                indexed_count=42,
                rebuilt=False,
            )

            result = main(["--image-semantic", "--image-sets", "LEA,DOM"])

        self.assertEqual(result, 0)
        build_image_mock.assert_not_called()
        ensure_image_mock.assert_called_once_with(
            image_version="art_crop",
            set_codes=["lea", "dom"],
            verbose=True,
        )
        cache_status_mock.assert_called_once_with(["lea", "dom"])
        index_status_mock.assert_called_once_with(
            image_version="art_crop",
            set_codes=["lea", "dom"],
        )

    def test_main_with_rebuild_image_semantic(self):
        with (
            patch("mtg_card_intel.cli.sync_bulk_data") as sync_mock,
            patch("mtg_card_intel.cli.ensure_image_index") as ensure_image_mock,
            patch("mtg_card_intel.cli.build_image_index") as build_image_mock,
            patch("mtg_card_intel.cli._print_image_cache_status") as cache_status_mock,
            patch("mtg_card_intel.cli._print_image_index_status") as index_status_mock,
        ):
            sync_mock.return_value = SyncReport(
                bulk_type="default_cards",
                status="completed",
                row_count=123,
                downloaded=False,
                rebuilt_database=True,
            )
            build_image_mock.return_value = IndexReport(
                provider="openai/clip-vit-base-patch32",
                collection_name="art_images",
                indexed_count=42,
                rebuilt=True,
            )

            result = main(
                [
                    "--rebuild-image-semantic",
                    "--image-sets",
                    "LEA,DOM",
                    "--image-index-version",
                    "art_crop",
                ]
            )

        self.assertEqual(result, 0)
        ensure_image_mock.assert_not_called()
        build_image_mock.assert_called_once_with(
            image_version="art_crop",
            set_codes=["lea", "dom"],
            rebuild=True,
            verbose=True,
        )
        cache_status_mock.assert_called_once_with(["lea", "dom"])
        index_status_mock.assert_called_once_with(
            image_version="art_crop",
            set_codes=["lea", "dom"],
        )
