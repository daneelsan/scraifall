"""Focused tests for the local ScrAIFall MCP handlers."""

# pylint: disable=missing-class-docstring,missing-function-docstring,consider-using-with

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from mtg_card_intel.config import Settings, configure_settings
from mtg_card_intel.mcp_server import (
    find_similar_art_from_card_tool,
    find_similar_art_from_path_tool,
    get_card_image_tool,
    get_system_status_tool,
    search_art_tool,
    search_cards_tool,
)
from mtg_card_intel.storage import SQLiteStore
from mtg_card_intel.types import CardMatch


class McpServerTests(unittest.TestCase):
    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        base = Path(self.tempdir.name)
        self.settings = configure_settings(
            Settings(
                data_dir=base / "data",
                raw_dir=base / "data" / "raw",
                images_dir=base / "data" / "images",
                chroma_dir=base / "data" / "chroma",
                database_path=base / "data" / "mtg.sqlite3",
                benchmark_path=base / "data" / "benchmarks" / "example_queries.json",
                project_settings_path=base / "data" / "scraifall_settings.json",
                default_image_sets=("lea", "dom"),
            )
        )
        self.store = SQLiteStore(self.settings.database_path)
        self.store.initialize()
        self._populate_fixture_data()

    def tearDown(self):
        self.tempdir.cleanup()

    def _populate_fixture_data(self):
        normal_path = self.settings.images_dir / "alpha-card" / "alpha-card_root_normal.jpg"
        art_path = self.settings.images_dir / "alpha-card" / "alpha-card_root_art_crop.jpg"
        normal_path.parent.mkdir(parents=True, exist_ok=True)
        normal_path.write_bytes(b"normal")
        art_path.write_bytes(b"art")
        self.store.replace_cards(
            cards=[
                {
                    "scryfall_id": "alpha-card",
                    "oracle_id": "oracle-alpha",
                    "name": "Alpha Card",
                    "mana_cost": "{1}{R}",
                    "cmc": 2,
                    "type_line": "Creature — Wizard",
                    "oracle_text": "Draw a card.",
                    "search_text": "Alpha Card Creature Wizard Draw a card",
                    "colors": ["R"],
                    "color_identity": ["R"],
                    "keywords": [],
                    "legalities": {"legacy": "legal"},
                    "set_code": "lea",
                    "collector_number": "1",
                    "rarity": "rare",
                    "layout": "normal",
                    "image_status": "highres_scan",
                    "released_at": "1993-08-05",
                    "flavor_text": None,
                    "has_image": True,
                    "metadata": {},
                }
            ],
            faces=[],
            images=[
                {
                    "image_id": "alpha-normal",
                    "card_id": "alpha-card",
                    "face_index": None,
                    "image_version": "normal",
                    "remote_url": "https://example.invalid/alpha-normal.jpg",
                    "local_path": str(normal_path),
                    "status": "downloaded",
                    "downloaded_at": "2026-11-24T01:00:00+00:00",
                },
                {
                    "image_id": "alpha-art",
                    "card_id": "alpha-card",
                    "face_index": None,
                    "image_version": "art_crop",
                    "remote_url": "https://example.invalid/alpha-art.jpg",
                    "local_path": str(art_path),
                    "status": "downloaded",
                    "downloaded_at": "2026-11-24T01:00:01+00:00",
                },
            ],
        )

    def test_search_cards_rejects_mixed_primary_query_modes(self):
        payload = search_cards_tool(
            name="bolt",
            oracle="damage",
            settings=self.settings,
        )

        self.assertEqual(payload["status"], "blocked")
        self.assertIn("exactly one primary query mode", payload["message"])

    def test_search_cards_semantic_blocks_when_index_missing(self):
        payload = search_cards_tool(
            semantic="board wipe",
            settings=self.settings,
        )

        self.assertEqual(payload["status"], "blocked")
        self.assertIn("Semantic search is not ready", payload["message"])
        self.assertEqual(payload["universe_info"]["source"], "saved_default")
        self.assertEqual(payload["query_info"]["effective_set_codes"], ["lea", "dom"])

    def test_search_cards_semantic_includes_provenance_and_normalization(self):
        with (
            patch("mtg_card_intel.mcp_server._text_index_readiness") as readiness_mock,
            patch("mtg_card_intel.mcp_server.find_cards_impl") as search_mock,
        ):
            readiness_mock.return_value = {"status": "ready", "message": None}
            search_mock.return_value = [
                CardMatch(
                    card=self.store.fetch_card_by_id("alpha-card"),
                    score=0.81,
                    mode="semantic",
                    explanation="demo",
                )
            ]

            payload = search_cards_tool(
                semantic="board wipe",
                normalize_mtg_lingo=True,
                top_k=5,
                settings=self.settings,
            )

        self.assertEqual(payload["status"], "ready")
        self.assertEqual(payload["query_info"]["mcp_tool_name"], "search_cards")
        self.assertIn("search_cards(", payload["query_info"]["mcp_tool_call"])
        self.assertIn("find_cards(", payload["query_info"]["backend_python_call"])
        self.assertEqual(payload["query_info"]["original_query"], "board wipe")
        self.assertEqual(payload["query_info"]["normalized_query"], "board wipe")
        self.assertEqual(payload["query_info"]["detected_concepts"], ["mass_removal"])
        self.assertIn("concepts:", payload["query_info"]["effective_query"])
        self.assertEqual(payload["query_info"]["effective_set_codes"], ["lea", "dom"])
        self.assertEqual(payload["universe_info"]["source"], "saved_default")
        self.assertEqual(payload["presentation_guidance"]["answer_mode"], "text_list")
        self.assertEqual(payload["presentation_guidance"]["preferred_image_variant"], "normal")
        self.assertTrue(payload["presentation_guidance"]["show_provenance_by_default"])
        self.assertIn("variant='normal'", payload["presentation_guidance"]["demo_notes"][0])

    def test_search_cards_mana_dork_query_includes_presentation_guidance(self):
        with (
            patch("mtg_card_intel.mcp_server._text_index_readiness") as readiness_mock,
            patch("mtg_card_intel.mcp_server.find_cards_impl") as search_mock,
        ):
            readiness_mock.return_value = {"status": "ready", "message": None}
            search_mock.return_value = [
                CardMatch(
                    card=self.store.fetch_card_by_id("alpha-card"),
                    score=0.77,
                    mode="semantic",
                    explanation="demo",
                )
            ]

            payload = search_cards_tool(
                semantic="good mana dorks",
                normalize_mtg_lingo=True,
                top_k=5,
                settings=self.settings,
            )

        self.assertEqual(payload["status"], "ready")
        self.assertEqual(payload["query_info"]["detected_concepts"], ["mana_creature"])
        self.assertEqual(payload["presentation_guidance"]["recommended_subset"], "creature_only")
        self.assertEqual(payload["presentation_guidance"]["subset_rule"]["field"], "type_line")
        self.assertEqual(payload["presentation_guidance"]["subset_rule"]["contains"], "Creature")
        self.assertIn("mana dork", payload["presentation_guidance"]["reason"])

    def test_search_cards_blocked_mana_dork_query_still_includes_presentation_guidance(self):
        payload = search_cards_tool(
            semantic="good mana dorks",
            normalize_mtg_lingo=True,
            settings=self.settings,
        )

        self.assertEqual(payload["status"], "blocked")
        self.assertEqual(payload["query_info"]["detected_concepts"], ["mana_creature"])
        self.assertEqual(payload["presentation_guidance"]["recommended_subset"], "creature_only")

    def test_search_cards_accepts_colors_and_mana_value_filters(self):
        with (
            patch("mtg_card_intel.mcp_server._text_index_readiness") as readiness_mock,
            patch("mtg_card_intel.mcp_server.find_cards_impl") as search_mock,
        ):
            readiness_mock.return_value = {"status": "ready", "message": None}
            search_mock.return_value = []

            payload = search_cards_tool(
                semantic="board wipe",
                colors=["w"],
                mana_value_max=5,
                settings=self.settings,
            )

        self.assertEqual(payload["status"], "empty")
        self.assertEqual(payload["query_info"]["effective_colors"], ["W"])
        self.assertEqual(payload["query_info"]["effective_mana_value_max"], 5)
        search_mock.assert_called_once_with(
            name=None,
            oracle=None,
            semantic="board wipe",
            colors=["W"],
            color_identity=None,
            mv=None,
            mv_min=None,
            mv_max=5,
            set_codes=["lea", "dom"],
            top_k=10,
            min_score=None,
            has_image=None,
            normalize_mtg_lingo=False,
            settings=self.settings,
        )

    def test_search_cards_accepts_color_identity_filters(self):
        with patch("mtg_card_intel.mcp_server.find_cards_impl") as search_mock:
            search_mock.return_value = []

            payload = search_cards_tool(
                name="Ajani",
                color_identity=["w", "g"],
                settings=self.settings,
            )

        self.assertEqual(payload["status"], "empty")
        self.assertEqual(payload["query_info"]["effective_color_identity"], ["W", "G"])
        search_mock.assert_called_once_with(
            name="Ajani",
            oracle=None,
            semantic=None,
            colors=None,
            color_identity=["W", "G"],
            mv=None,
            mv_min=None,
            mv_max=None,
            set_codes=["lea", "dom"],
            top_k=10,
            min_score=None,
            has_image=None,
            normalize_mtg_lingo=False,
            settings=self.settings,
        )

    def test_search_cards_maps_exact_mana_value_filter(self):
        with patch("mtg_card_intel.mcp_server.find_cards_impl") as search_mock:
            search_mock.return_value = []

            payload = search_cards_tool(
                oracle="destroy target creature",
                mana_value=3,
                settings=self.settings,
            )

        self.assertEqual(payload["status"], "empty")
        self.assertEqual(payload["query_info"]["effective_mana_value"], 3)
        self.assertIn("mana_value=3", payload["query_info"]["mcp_tool_call"])
        self.assertIn("mv=3", payload["query_info"]["backend_python_call"])
        search_mock.assert_called_once_with(
            name=None,
            oracle="destroy target creature",
            semantic=None,
            colors=None,
            color_identity=None,
            mv=3,
            mv_min=None,
            mv_max=None,
            set_codes=["lea", "dom"],
            top_k=10,
            min_score=None,
            has_image=None,
            normalize_mtg_lingo=False,
            settings=self.settings,
        )

    def test_search_cards_all_sets_override_uses_full_card_corpus(self):
        with patch("mtg_card_intel.mcp_server.find_cards_impl") as search_mock:
            search_mock.return_value = []

            payload = search_cards_tool(
                name="Ajani",
                all_sets=True,
                settings=self.settings,
            )

        self.assertEqual(payload["status"], "empty")
        self.assertEqual(payload["universe_info"]["source"], "all_cards")
        self.assertEqual(payload["query_info"]["effective_set_codes"], [])
        search_mock.assert_called_once_with(
            name="Ajani",
            oracle=None,
            semantic=None,
            colors=None,
            color_identity=None,
            mv=None,
            mv_min=None,
            mv_max=None,
            set_codes=None,
            top_k=10,
            min_score=None,
            has_image=None,
            normalize_mtg_lingo=False,
            settings=self.settings,
        )

    def test_search_cards_rejects_invalid_color_codes(self):
        with self.assertRaisesRegex(ValueError, "Unsupported colors value"):
            search_cards_tool(
                semantic="board wipe",
                colors=["X"],
                settings=self.settings,
            )

    def test_search_cards_rejects_conflicting_mana_value_filters(self):
        with self.assertRaisesRegex(ValueError, "Provide either mana_value"):
            search_cards_tool(
                semantic="board wipe",
                mana_value=4,
                mana_value_max=5,
                settings=self.settings,
            )

    def test_search_cards_rejects_inverted_mana_value_range(self):
        with self.assertRaisesRegex(ValueError, "mana_value_min cannot be greater"):
            search_cards_tool(
                semantic="board wipe",
                mana_value_min=6,
                mana_value_max=3,
                settings=self.settings,
            )

    def test_search_art_uses_saved_default_image_universe(self):
        with (
            patch("mtg_card_intel.mcp_server._image_index_readiness") as readiness_mock,
            patch("mtg_card_intel.mcp_server.find_cards_by_image_query_impl") as search_mock,
        ):
            readiness_mock.return_value = {"status": "ready", "message": None}
            search_mock.return_value = [
                CardMatch(
                    card=self.store.fetch_card_by_id("alpha-card"),
                    score=0.72,
                    mode="image_semantic",
                    explanation="demo",
                )
            ]

            payload = search_art_tool(query="wizard art", settings=self.settings)

        self.assertEqual(payload["status"], "ready")
        self.assertEqual(payload["universe_info"]["source"], "saved_default")
        self.assertEqual(payload["universe_info"]["effective_set_codes"], ["lea", "dom"])
        self.assertIn("search_art(", payload["query_info"]["mcp_tool_call"])
        self.assertIn("find_cards_by_image_query(", payload["query_info"]["backend_python_call"])
        self.assertEqual(payload["query_info"]["effective_set_codes"], ["lea", "dom"])
        self.assertEqual(payload["presentation_guidance"]["answer_mode"], "image_first")
        self.assertEqual(payload["presentation_guidance"]["preferred_image_variant"], "art_crop")
        self.assertTrue(payload["presentation_guidance"]["should_render_images"])
        self.assertTrue(payload["presentation_guidance"]["avoid_fallback_to_other_tools"])
        search_mock.assert_called_once_with(
            query="wizard art",
            set_codes=["lea", "dom"],
            colors=None,
            color_identity=None,
            mana_value=None,
            mana_value_min=None,
            mana_value_max=None,
            top_k=20,
            min_score=None,
            settings=self.settings,
        )

    def test_search_art_accepts_metadata_filters(self):
        with (
            patch("mtg_card_intel.mcp_server._image_index_readiness") as readiness_mock,
            patch("mtg_card_intel.mcp_server.find_cards_by_image_query_impl") as search_mock,
        ):
            readiness_mock.return_value = {"status": "ready", "message": None}
            search_mock.return_value = []

            payload = search_art_tool(
                query="people eating food",
                colors=["r"],
                mana_value_max=4,
                settings=self.settings,
            )

        self.assertEqual(payload["status"], "empty")
        self.assertEqual(payload["query_info"]["effective_colors"], ["R"])
        self.assertEqual(payload["query_info"]["effective_mana_value_max"], 4)
        search_mock.assert_called_once_with(
            query="people eating food",
            set_codes=["lea", "dom"],
            colors=["R"],
            color_identity=None,
            mana_value=None,
            mana_value_min=None,
            mana_value_max=4,
            top_k=20,
            min_score=None,
            settings=self.settings,
        )

    def test_find_similar_art_from_card_accepts_metadata_filters(self):
        with (
            patch("mtg_card_intel.mcp_server._image_index_readiness") as readiness_mock,
            patch("mtg_card_intel.mcp_server.find_similar_card_art_impl") as search_mock,
        ):
            readiness_mock.return_value = {"status": "ready", "message": None}
            search_mock.return_value = []

            payload = find_similar_art_from_card_tool(
                card_id="alpha-card",
                color_identity=["r"],
                mana_value=2,
                settings=self.settings,
            )

        self.assertEqual(payload["status"], "empty")
        self.assertEqual(payload["query_info"]["effective_color_identity"], ["R"])
        self.assertEqual(payload["query_info"]["effective_mana_value"], 2)
        self.assertEqual(payload["presentation_guidance"]["answer_mode"], "image_first")
        search_mock.assert_called_once_with(
            card_id="alpha-card",
            set_codes=["lea", "dom"],
            colors=None,
            color_identity=["R"],
            mana_value=2,
            mana_value_min=None,
            mana_value_max=None,
            top_k=20,
            min_score=None,
            settings=self.settings,
        )

    def test_find_similar_art_from_path_rejects_invalid_color_codes(self):
        with self.assertRaisesRegex(ValueError, "Unsupported colors value"):
            find_similar_art_from_path_tool(
                local_image_path="/tmp/example.jpg",
                colors=["X"],
                settings=self.settings,
            )

    def test_get_system_status_reports_missing_sqlite_without_creating_it(self):
        isolated_base = Path(self.tempdir.name) / "isolated"
        isolated_settings = configure_settings(
            Settings(
                data_dir=isolated_base / "data",
                raw_dir=isolated_base / "data" / "raw",
                images_dir=isolated_base / "data" / "images",
                chroma_dir=isolated_base / "data" / "chroma",
                database_path=isolated_base / "data" / "mtg.sqlite3",
                benchmark_path=isolated_base / "data" / "benchmarks" / "example_queries.json",
                project_settings_path=isolated_base / "data" / "scraifall_settings.json",
                default_image_sets=(),
            )
        )

        payload = get_system_status_tool(settings=isolated_settings)

        self.assertEqual(payload["status"], "blocked")
        self.assertFalse(payload["database"]["exists"])
        self.assertFalse(isolated_settings.database_path.exists())
        self.assertFalse(payload["demo_readiness"]["literal_text_search"]["ready"])
        self.assertEqual(payload["presentation_guidance"]["answer_mode"], "status_summary")

    def test_get_system_status_returns_demo_ready_shape(self):
        with (
            patch("mtg_card_intel.mcp_server._cli_text_index_status_payload") as text_mock,
            patch("mtg_card_intel.mcp_server._cli_image_cache_status_payload") as corpus_mock,
            patch("mtg_card_intel.mcp_server._cli_image_index_status_payload") as image_mock,
        ):
            text_mock.return_value = {
                "status": "fresh",
                "reason": None,
                "collection_name": "cards_text",
                "provider": "local",
                "indexed_count": 1,
                "updated_at": "2026-11-24T01:00:00+00:00",
            }
            corpus_mock.return_value = {
                "set_scope": ["lea", "dom"],
                "total_cards": 1,
                "cached_cards_by_version": {"normal": 1, "art_crop": 1},
                "latest_run": None,
            }
            image_mock.return_value = {
                "status": "fresh",
                "reason": None,
                "collection_name": "art_images",
                "provider": "local_image",
                "model_name": "openai/clip-vit-base-patch32",
                "image_version": "art_crop",
                "indexed_count": 1,
                "cached_source_images": 1,
                "updated_at": "2026-11-24T01:00:00+00:00",
                "set_scope": ["lea", "dom"],
            }

            payload = get_system_status_tool(settings=self.settings)

        self.assertEqual(payload["status"], "ready")
        self.assertEqual(payload["image_universe"]["source"], "saved_default")
        self.assertEqual(payload["image_universe"]["effective_set_codes"], ["lea", "dom"])
        self.assertTrue(payload["demo_readiness"]["semantic_text_search"]["ready"])
        self.assertTrue(payload["demo_readiness"]["art_concept_search"]["ready"])
        self.assertEqual(payload["presentation_guidance"]["answer_mode"], "status_summary")
        self.assertIn("Summarize readiness", payload["presentation_guidance"]["transparency_note"])

    def test_get_system_status_surfaces_unreadable_cached_image_reason(self):
        with (
            patch("mtg_card_intel.mcp_server._cli_text_index_status_payload") as text_mock,
            patch("mtg_card_intel.mcp_server._cli_image_cache_status_payload") as corpus_mock,
            patch("mtg_card_intel.mcp_server._cli_image_index_status_payload") as image_mock,
        ):
            text_mock.return_value = {
                "status": "fresh",
                "reason": None,
                "collection_name": "cards_text",
                "provider": "local",
                "indexed_count": 1,
                "updated_at": "2026-11-24T01:00:00+00:00",
            }
            corpus_mock.return_value = {
                "set_scope": ["lea", "dom"],
                "total_cards": 1,
                "cached_cards_by_version": {"normal": 1, "art_crop": 1},
                "latest_run": None,
            }
            image_mock.return_value = {
                "status": "partial",
                "reason": "1 cached file unreadable during embedding; is present on disk but could not be indexed.",
                "collection_name": "art_images",
                "provider": "local_image",
                "model_name": "openai/clip-vit-base-patch32",
                "image_version": "art_crop",
                "indexed_count": 8148,
                "cached_source_images": 8149,
                "updated_at": "2026-11-24T01:00:00+00:00",
                "set_scope": ["lea", "dom"],
                "failed_to_index_count": 1,
            }

            payload = get_system_status_tool(settings=self.settings)

        self.assertEqual(payload["status"], "partial")
        self.assertFalse(payload["demo_readiness"]["art_concept_search"]["ready"])
        self.assertIn("unreadable", payload["demo_readiness"]["art_concept_search"]["reason"])
        self.assertEqual(payload["image_index"]["status"], "partial")
        self.assertEqual(payload["image_index"]["failed_to_index_count"], 1)

    def test_get_system_status_accepts_covering_image_index_run(self):
        run_id = self.store.start_image_index_run(
            model_name=self.settings.local_image_embedding_model,
            image_version="art_crop",
            set_scope=[],
            started_at="2026-11-25T01:50:00+00:00",
        )
        self.store.finish_image_index_run(
            run_id,
            indexed_count=1,
            skipped_count=0,
            failed_count=0,
            status="completed",
            ended_at="2026-11-25T01:56:48+00:00",
        )

        payload = get_system_status_tool(settings=self.settings)

        self.assertEqual(payload["image_index"]["status"], "fresh")
        self.assertEqual(payload["image_index"]["indexed_count"], 1)
        self.assertEqual(payload["image_index"]["cached_source_images"], 1)
        self.assertEqual(payload["image_index"]["updated_at"], "2026-11-25T01:56:48+00:00")
        self.assertEqual(payload["image_index"]["set_scope"], ["lea", "dom"])
        self.assertTrue(payload["demo_readiness"]["art_concept_search"]["ready"])
        self.assertTrue(payload["demo_readiness"]["image_to_image_search"]["ready"])

    def test_find_similar_art_from_path_returns_friendly_format_message(self):
        query_path = Path(self.tempdir.name) / "reference.heic"
        query_path.write_bytes(b"not-a-real-heic")
        with (
            patch("mtg_card_intel.mcp_server._image_index_readiness") as readiness_mock,
            patch("mtg_card_intel.mcp_server.find_cards_by_similar_image_impl") as similar_mock,
        ):
            readiness_mock.return_value = {"status": "ready", "message": None}
            similar_mock.side_effect = ValueError(
                "Unsupported or unreadable reference image. Received .heic and could not decode it locally. Please convert it to JPEG or PNG and try again."
            )

            payload = find_similar_art_from_path_tool(
                local_image_path=str(query_path),
                settings=self.settings,
            )

        self.assertEqual(payload["status"], "blocked")
        self.assertIn("Please convert it to JPEG or PNG", payload["message"])

    def test_get_card_image_returns_absolute_local_paths(self):
        payload = get_card_image_tool(card_id="alpha-card", settings=self.settings)

        self.assertEqual(payload["status"], "ready")
        self.assertTrue(Path(payload["preferred_image_path"]).is_absolute())
        self.assertEqual(
            Path(payload["image_paths"]["normal"]).name,
            "alpha-card_root_normal.jpg",
        )
        self.assertEqual(
            Path(payload["image_paths"]["art_crop"]).name,
            "alpha-card_root_art_crop.jpg",
        )


if __name__ == "__main__":
    unittest.main()
