"""Focused tests for the local ScrAIFall MCP handlers."""

# pylint: disable=missing-class-docstring,missing-function-docstring,consider-using-with

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from mtg_card_intel.config import Settings, configure_settings
from mtg_card_intel.mcp_server import (
    find_similar_art_from_path_tool,
    get_card_image_tool,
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
        search_mock.assert_called_once_with(
            query="wizard art",
            set_codes=["lea", "dom"],
            top_k=20,
            min_score=None,
            settings=self.settings,
        )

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
