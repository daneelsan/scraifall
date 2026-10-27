import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from mtg_card_intel.config import Settings, configure_settings
from mtg_card_intel.index_state import mark_text_index_fresh
from mtg_card_intel.normalize import build_search_text
from mtg_card_intel.storage import SQLiteStore
from mtg_card_intel.types import CardMatch
from mtg_card_intel.web import create_app


class WebAppTests(unittest.TestCase):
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
        self.store = SQLiteStore(self.settings.database_path)
        self.store.initialize()
        image_path = self.settings.images_dir / "bolt" / "bolt_root_normal.jpg?1783948679"
        image_path.parent.mkdir(parents=True, exist_ok=True)
        image_path.write_bytes(b"fake-image")
        self.store.replace_cards(
            [
                {
                    "scryfall_id": "bolt",
                    "oracle_id": "o-bolt",
                    "name": "Lightning Bolt",
                    "mana_cost": "{R}",
                    "cmc": 1,
                    "type_line": "Instant",
                    "oracle_text": "Lightning Bolt deals 3 damage to any target.",
                    "search_text": build_search_text(
                        {
                            "name": "Lightning Bolt",
                            "type_line": "Instant",
                            "oracle_text": "Lightning Bolt deals 3 damage to any target.",
                            "keywords": [],
                            "colors": ["R"],
                            "color_identity": ["R"],
                            "rarity": "common",
                            "set": "lea",
                            "layout": "normal",
                        }
                    ),
                    "colors": ["R"],
                    "color_identity": ["R"],
                    "keywords": [],
                    "legalities": {"modern": "legal", "legacy": "legal"},
                    "set_code": "lea",
                    "collector_number": "161",
                    "rarity": "common",
                    "layout": "normal",
                    "image_status": "highres_scan",
                    "released_at": "1993-08-05",
                    "flavor_text": None,
                    "has_image": True,
                    "metadata": {},
                },
                {
                    "scryfall_id": "ritual",
                    "oracle_id": "o-ritual",
                    "name": "Dark Ritual",
                    "mana_cost": "{B}",
                    "cmc": 1,
                    "type_line": "Instant",
                    "oracle_text": "Add {B}{B}{B}.",
                    "search_text": build_search_text(
                        {
                            "name": "Dark Ritual",
                            "type_line": "Instant",
                            "oracle_text": "Add {B}{B}{B}.",
                            "keywords": [],
                            "colors": ["B"],
                            "color_identity": ["B"],
                            "rarity": "common",
                            "set": "lea",
                            "layout": "normal",
                        }
                    ),
                    "colors": ["B"],
                    "color_identity": ["B"],
                    "keywords": [],
                    "legalities": {"modern": "not_legal"},
                    "set_code": "lea",
                    "collector_number": "105",
                    "rarity": "common",
                    "layout": "normal",
                    "image_status": "highres_scan",
                    "released_at": "1993-08-05",
                    "flavor_text": None,
                    "has_image": False,
                    "metadata": {},
                },
                {
                    "scryfall_id": "unsummon",
                    "oracle_id": "o-unsummon",
                    "name": "Unsummon",
                    "mana_cost": "{U}",
                    "cmc": 1,
                    "type_line": "Instant",
                    "oracle_text": "Return target creature to its owner's hand.",
                    "search_text": build_search_text(
                        {
                            "name": "Unsummon",
                            "type_line": "Instant",
                            "oracle_text": "Return target creature to its owner's hand.",
                            "keywords": [],
                            "colors": ["U"],
                            "color_identity": ["U"],
                            "rarity": "common",
                            "set": "lea",
                            "layout": "normal",
                        }
                    ),
                    "colors": ["U"],
                    "color_identity": ["U"],
                    "keywords": [],
                    "legalities": {"modern": "legal", "legacy": "legal"},
                    "set_code": "lea",
                    "collector_number": "86",
                    "rarity": "common",
                    "layout": "normal",
                    "image_status": "highres_scan",
                    "released_at": "1993-08-05",
                    "flavor_text": None,
                    "has_image": True,
                    "metadata": {},
                },
            ],
            [],
            [
                {
                    "image_id": "bolt:root:normal",
                    "card_id": "bolt",
                    "face_index": None,
                    "image_version": "normal",
                    "remote_url": "https://img.example.test/bolt.jpg",
                    "local_path": str(image_path),
                    "status": "downloaded",
                    "downloaded_at": "2026-10-26T12:00:00+00:00",
                }
            ],
        )
        self.client = TestClient(create_app())

    def tearDown(self):
        self.tempdir.cleanup()

    def test_health_route_returns_ok_payload(self):
        response = self.client.get("/health")

        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["app"], "scraifall")
        self.assertIn("database_exists", payload)
        self.assertTrue(payload["database_exists"])

    def test_homepage_renders_web_shell(self):
        response = self.client.get("/")

        self.assertEqual(response.status_code, 200)
        text = response.text
        self.assertIn("Scr", text)
        self.assertIn("AI", text)
        self.assertIn("Fall", text)
        self.assertIn("Search by card name", text)
        self.assertIn("Concept search", text)
        self.assertIn("same idea in different words", text.lower())
        self.assertIn('name="query_mode"', text)
        self.assertIn('name="query"', text)
        self.assertIn("Name: direct lookup by card title.", text)
        self.assertIn("Filters", text)
        self.assertIn("Advanced", text)
        self.assertIn("search-combo-bar", text)
        self.assertIn("Use fuzzy fallback for name typos", text)
        self.assertIn("Semantic min score", text)
        self.assertIn("Searching concept index... This can take a moment on CPU.", text)
        self.assertIn("show match details", text.lower())
        self.assertIn("Image corpus status", text)
        self.assertIn("Cards in current image corpus", text)
        self.assertIn("System status", text)
        self.assertIn("Model loaded in web process", text)
        self.assertIn("Not loaded yet", text)
        self.assertIn("Relevant links", text)
        self.assertIn("Dedicated search page", text)
        self.assertIn("Show cache command", text)
        self.assertIn("scraifall-setup-web --image-corpus", text)

    def test_search_page_renders_matching_cards(self):
        response = self.client.get(
            "/search",
            params={"query_mode": "name", "query": "Lightning Bolt", "top_k": 3},
        )

        self.assertEqual(response.status_code, 200)
        text = response.text
        self.assertIn("Image corpus status", text)
        self.assertIn("System status", text)
        self.assertIn("Exact words on the card", text)
        self.assertIn("Same idea, different wording", text)
        self.assertIn("Name: direct lookup by card title.", text)
        self.assertIn("Filters", text)
        self.assertIn("Advanced", text)
        self.assertIn("data-search-loading", text)
        self.assertIn("Lightning Bolt", text)
        self.assertIn("1 shown", text)
        self.assertIn("/cards/bolt", text)
        self.assertIn("/cached-images/bolt/bolt_root_normal.jpg", text)
        self.assertIn("find_cards(name=&#34;Lightning Bolt&#34;, top_k=3)", text)
        self.assertIn("mana-symbol mana-r", text)
        self.assertIn("rarity-badge rarity-common", text)
        self.assertIn("1993", text)
        self.assertNotIn("1993-08-05", text)
        self.assertIn("card-hover-preview", text)

    def test_search_page_supports_set_filter(self):
        response = self.client.get(
            "/search",
            params={"name": "Lightning Bolt", "set_codes": "APC", "top_k": 3},
        )

        self.assertEqual(response.status_code, 200)
        text = response.text
        self.assertIn("No matching cards found", text)
        self.assertIn("set_codes=[&#39;apc&#39;]", text)

    def test_search_page_set_filter_keeps_matching_set(self):
        response = self.client.get(
            "/search",
            params={"name": "Lightning Bolt", "set_codes": "LEA", "top_k": 3},
        )

        self.assertEqual(response.status_code, 200)
        text = response.text
        self.assertIn("Lightning Bolt", text)
        self.assertIn("LEA", text)

    def test_search_page_supports_oracle_query(self):
        response = self.client.get(
            "/search",
            params={"query_mode": "oracle", "query": "deals 3 damage to any target", "top_k": 3},
        )

        self.assertEqual(response.status_code, 200)
        text = response.text
        self.assertIn("Lightning Bolt", text)
        self.assertIn("1 shown", text)
        self.assertIn(
            "find_cards(oracle=&#34;deals 3 damage to any target&#34;, top_k=3)",
            text,
        )
        self.assertIn("Oracle: exact words from the rules text.", text)

    def test_search_page_supports_semantic_query(self):
        mark_text_index_fresh(
            provider="fake",
            indexed_count=3,
            source_run_id=1,
            bulk_type="default_cards",
            bulk_updated_at="2026-10-26T12:00:00+00:00",
            settings=self.settings,
        )
        semantic_match = CardMatch(
            card=self.store.fetch_card_by_id("bolt"),
            score=0.91,
            mode="semantic",
            explanation="Semantic match with cosine-derived score 0.910",
        )

        with patch(
            "mtg_card_intel.web.app.find_cards",
            return_value=[semantic_match],
        ) as find_cards_mock:
            response = self.client.get(
                "/search",
                params={"query_mode": "semantic", "query": "kill any monster", "top_k": 3},
            )

        self.assertEqual(response.status_code, 200)
        text = response.text
        self.assertIn("Lightning Bolt", text)
        self.assertIn("semantic", text)
        self.assertIn(
            "find_cards(semantic=&#34;kill any monster&#34;, top_k=3)",
            text,
        )
        self.assertIn("Concept: similar meaning, even with different wording.", text)
        find_cards_mock.assert_called_once_with(
            semantic="kill any monster",
            top_k=3,
            set_codes=[],
        )

    def test_search_page_passes_semantic_min_score(self):
        mark_text_index_fresh(
            provider="fake",
            indexed_count=3,
            source_run_id=1,
            bulk_type="default_cards",
            bulk_updated_at="2026-10-26T12:00:00+00:00",
            settings=self.settings,
        )

        with patch("mtg_card_intel.web.app.find_cards", return_value=[]) as find_cards_mock:
            response = self.client.get(
                "/search",
                params={
                    "query_mode": "semantic",
                    "query": "kill any monster",
                    "top_k": 3,
                    "semantic_min_score": "0.35",
                    "set_codes": "LEA",
                },
            )

        self.assertEqual(response.status_code, 200)
        self.assertIn(
            "find_cards(semantic=&#34;kill any monster&#34;, top_k=3, set_codes=[&#39;lea&#39;], min_score=0.35)",
            response.text,
        )
        find_cards_mock.assert_called_once_with(
            semantic="kill any monster",
            top_k=3,
            set_codes=["lea"],
            min_score=0.35,
        )

    def test_search_page_blocks_semantic_when_index_is_not_ready(self):
        response = self.client.get(
            "/search",
            params={"query_mode": "semantic", "query": "kill any monster", "top_k": 3},
        )

        self.assertEqual(response.status_code, 200)
        text = response.text
        self.assertIn("Concept search is not ready yet", text)
        self.assertIn("uv run scraifall-setup-web --semantic", text)
        self.assertIn("uv run scraifall-setup-web --rebuild-semantic", text)
        self.assertIn("Model loaded in web process", text)

    def test_search_page_rejects_name_and_oracle_together(self):
        response = self.client.get(
            "/search",
            params={"name": "Lightning Bolt", "oracle": "damage"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertIn(
            "Use either card name, Oracle text, or Concept search",
            response.text,
        )

    def test_search_page_rejects_semantic_with_other_query_modes(self):
        response = self.client.get(
            "/search",
            params={"oracle": "damage", "semantic": "kill any monster"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertIn(
            "Use either card name, Oracle text, or Concept search",
            response.text,
        )

    def test_fuzzy_name_checkbox_recovers_typo(self):
        response = self.client.get(
            "/search",
            params={
                "query_mode": "name",
                "query": "Lightnng Bolt",
                "fuzzy_name": "1",
                "show_explanations": "1",
            },
        )

        self.assertEqual(response.status_code, 200)
        text = response.text
        self.assertIn("Lightning Bolt", text)
        self.assertIn("closest fuzzy match", text)
        self.assertIn("name_fuzzy", text)

    def test_has_image_only_filter_hides_non_image_cards(self):
        response = self.client.get("/search", params={"name": "Dark", "has_image_only": "1"})

        self.assertEqual(response.status_code, 200)
        text = response.text
        self.assertNotIn("Dark Ritual", text)
        self.assertIn("No matching cards found", text)

    def test_search_page_shows_image_corpus_note_for_missing_images(self):
        response = self.client.get("/search", params={"name": "Unsummon", "top_k": 3})

        self.assertEqual(response.status_code, 200)
        text = response.text
        self.assertIn("Unsummon", text)
        self.assertIn("Image not cached in the local image corpus yet", text)

    def test_card_detail_page_renders_card_metadata(self):
        response = self.client.get("/cards/bolt")

        self.assertEqual(response.status_code, 200)
        text = response.text
        self.assertIn("Lightning Bolt", text)
        self.assertIn("/cached-images/bolt/bolt_root_normal.jpg", text)
        self.assertIn("Oracle text:", text)
        self.assertIn("Scryfall ID", text)
        self.assertIn("Back to search", text)
        self.assertIn("mana-symbol mana-r", text)
        self.assertIn("<dd>1993</dd>", text)

    def test_card_detail_missing_returns_404_page(self):
        response = self.client.get("/cards/missing-card")

        self.assertEqual(response.status_code, 404)
        self.assertIn("Card not found", response.text)
        self.assertIn("missing-card", response.text)

    def test_static_stylesheet_is_served(self):
        response = self.client.get("/static/app.css")

        self.assertEqual(response.status_code, 200)
        self.assertIn(":root", response.text)
        self.assertIn(".detail-grid", response.text)
