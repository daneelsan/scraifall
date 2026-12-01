import json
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
                project_settings_path=base / "data" / "scraifall_settings.json",
            )
        )
        self.settings = configure_settings.__globals__["_SETTINGS"]
        self.store = SQLiteStore(self.settings.database_path)
        self.store.initialize()
        image_path = self.settings.images_dir / "bolt" / "bolt_root_normal.jpg?1783948679"
        art_image_path = self.settings.images_dir / "bolt" / "bolt_root_art_crop.jpg?1783948679"
        image_path.parent.mkdir(parents=True, exist_ok=True)
        image_path.write_bytes(b"fake-image")
        art_image_path.write_bytes(b"fake-art-image")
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
                },
                {
                    "image_id": "bolt:root:art_crop",
                    "card_id": "bolt",
                    "face_index": None,
                    "image_version": "art_crop",
                    "remote_url": "https://img.example.test/bolt-art.jpg",
                    "local_path": str(art_image_path),
                    "status": "downloaded",
                    "downloaded_at": "2026-10-26T12:00:00+00:00",
                },
            ],
        )
        self.client = TestClient(create_app())

    def _mark_image_index_fresh(self, *, set_codes: list[str], indexed_count: int = 1):
        run_id = self.store.start_image_index_run(
            model_name=self.settings.local_image_embedding_model,
            image_version="art_crop",
            set_scope=set_codes,
            started_at="2026-10-26T12:00:00+00:00",
        )
        self.store.finish_image_index_run(
            run_id,
            indexed_count=indexed_count,
            skipped_count=0,
            failed_count=0,
            status="completed",
            ended_at="2026-10-26T12:05:00+00:00",
        )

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
        self.assertIn("/art-search", text)

    def test_art_search_page_renders_controls(self):
        response = self.client.get("/art-search")

        self.assertEqual(response.status_code, 200)
        text = response.text
        self.assertIn("Art concept search", text)
        self.assertIn('action="/art-search"', text)
        self.assertIn('name="search_mode" value="text"', text)
        self.assertIn('name="query"', text)
        self.assertIn('name="reference_image"', text)
        self.assertIn('name="set_codes"', text)
        self.assertIn('name="image_min_score"', text)
        self.assertIn('name="show_match_details"', text)
        self.assertIn("Search art", text)
        self.assertIn("Describe the art you want to find, or drop an image here", text)
        self.assertIn("Choose image", text)
        self.assertIn("Clear image", text)
        self.assertIn("cat in the art", text)

    def test_art_search_prefills_default_image_scope(self):
        self.settings.project_settings_path.write_text(
            json.dumps({"default_image_sets": ["lea", "dom"]}),
            encoding="utf-8",
        )

        response = self.client.get("/art-search")

        self.assertEqual(response.status_code, 200)
        text = response.text
        self.assertIn('name="set_codes"', text)
        self.assertIn('value=""', text)
        self.assertIn("Using the saved image universe by default (2 sets)", text)
        self.assertIn("Show saved sets", text)
        self.assertIn("Image universe", text)
        self.assertIn("Saved universe (2 sets)", text)

    def test_art_search_reloads_saved_default_image_scope_without_restart(self):
        response_before = self.client.get("/art-search")

        self.assertEqual(response_before.status_code, 200)
        self.assertNotIn("saved image universe by default", response_before.text)

        self.settings.project_settings_path.write_text(
            json.dumps({"default_image_sets": ["lea", "dom"]}),
            encoding="utf-8",
        )

        response_after = self.client.get("/art-search")

        self.assertEqual(response_after.status_code, 200)
        self.assertIn("Using the saved image universe by default (2 sets)", response_after.text)

    def test_art_search_requires_set_scope(self):
        response = self.client.get(
            "/art-search",
            params={"query": "cat in the art", "top_k": 5},
        )

        self.assertEqual(response.status_code, 200)
        self.assertIn(
            "Art concept search requires a saved image universe or one or more set codes",
            response.text,
        )

    def test_art_search_uses_saved_universe_when_override_is_blank(self):
        self.settings.project_settings_path.write_text(
            json.dumps({"default_image_sets": ["lea"]}),
            encoding="utf-8",
        )
        self._mark_image_index_fresh(set_codes=["lea"], indexed_count=1)

        with patch(
            "mtg_card_intel.web.app.find_cards_by_image_query",
            return_value=[
                CardMatch(
                    card=self.store.fetch_card_by_id("bolt"),
                    score=0.61,
                    mode="image_semantic",
                    explanation="Image concept match with cosine-derived score 0.610 from art_crop",
                )
            ],
        ) as image_query_mock:
            response = self.client.get(
                "/art-search",
                params={
                    "query": "lightning in the sky",
                    "top_k": 5,
                },
            )

        self.assertEqual(response.status_code, 200)
        image_query_mock.assert_called_once_with(
            query="lightning in the sky",
            top_k=5,
            set_codes=["lea"],
        )

    def test_art_search_blocks_when_index_is_not_ready(self):
        response = self.client.get(
            "/art-search",
            params={"query": "cat in the art", "set_codes": "LEA", "top_k": 5},
        )

        self.assertEqual(response.status_code, 200)
        text = response.text
        self.assertIn("Art concept search is not ready for LEA", text)
        self.assertIn("uv run scraifall setup image-search --sets LEA", text)
        self.assertNotIn("No local art matches were found in the selected sets.", text)

    def test_art_search_allows_subset_when_broader_scope_was_indexed(self):
        self._mark_image_index_fresh(set_codes=["lea", "dom"], indexed_count=2)

        with patch(
            "mtg_card_intel.web.app.find_cards_by_image_query",
            return_value=[
                CardMatch(
                    card=self.store.fetch_card_by_id("bolt"),
                    score=0.61,
                    mode="image_semantic",
                    explanation="Image concept match with cosine-derived score 0.610 from art_crop",
                )
            ],
        ) as image_query_mock:
            response = self.client.get(
                "/art-search",
                params={
                    "query": "lightning in the sky",
                    "set_codes": "LEA",
                    "top_k": 5,
                },
            )

        self.assertEqual(response.status_code, 200)
        self.assertIn("/cards/bolt", response.text)
        self.assertNotIn("Art concept search is not ready for LEA", response.text)
        image_query_mock.assert_called_once_with(
            query="lightning in the sky",
            top_k=5,
            set_codes=["lea"],
        )

    def test_art_search_invokes_image_query_and_renders_art_result(self):
        self._mark_image_index_fresh(set_codes=["lea"])

        with patch(
            "mtg_card_intel.web.app.find_cards_by_image_query",
            return_value=[
                CardMatch(
                    card=self.store.fetch_card_by_id("bolt"),
                    score=0.61,
                    mode="image_semantic",
                    explanation="Image concept match with cosine-derived score 0.610 from art_crop",
                )
            ],
        ) as image_query_mock:
            response = self.client.get(
                "/art-search",
                params={
                    "query": "lightning in the sky",
                    "set_codes": "LEA",
                    "top_k": 5,
                    "image_min_score": "0.20",
                },
            )

        self.assertEqual(response.status_code, 200)
        text = response.text
        self.assertIn("Art Gallery", text)
        self.assertIn("/cards/bolt", text)
        self.assertIn("/cached-images/bolt/bolt_root_normal.jpg", text)
        self.assertIn("/cached-images/bolt/bolt_root_art_crop.jpg", text)
        image_query_mock.assert_called_once_with(
            query="lightning in the sky",
            top_k=5,
            set_codes=["lea"],
            min_score=0.2,
        )
        self.assertIn("Art concept search", text)
        self.assertIn("Search art", text)
        self.assertIn('name="query"', text)
        self.assertIn("Image min score", text)
        self.assertIn("Advanced", text)
        self.assertIn("Show setup command", text)
        self.assertIn(
            "Searching local art concept index... This can take a moment on CPU.",
            text,
        )
        self.assertIn("Image corpus status", text)
        self.assertIn("Cards in current image corpus", text)
        self.assertIn("Image index status", text)
        self.assertIn("Model loaded in web process", text)
        self.assertIn("Not loaded yet", text)
        self.assertIn("Current scoped corpus", text)
        self.assertIn("uv run scraifall setup image-search --sets LEA", text)
        self.assertIn("art-results-grid", text)
        self.assertIn(
            "/art-search?reference_card_id=bolt&amp;set_codes=LEA",
            text,
        )
        self.assertIn("Lightning Bolt</a>", text)
        self.assertIn("0.61", text)

    def test_art_search_reference_card_invokes_similar_art_query(self):
        self._mark_image_index_fresh(set_codes=["lea"])

        with patch(
            "mtg_card_intel.web.app.find_similar_card_art",
            return_value=[
                CardMatch(
                    card=self.store.fetch_card_by_id("bolt"),
                    score=0.64,
                    mode="image_similarity",
                    explanation="Image similarity match from reference image",
                )
            ],
        ) as similar_art_mock:
            response = self.client.get(
                "/art-search",
                params={
                    "reference_card_id": "bolt",
                    "set_codes": "LEA",
                    "top_k": 9,
                    "image_min_score": "0.20",
                },
            )

        self.assertEqual(response.status_code, 200)
        text = response.text
        self.assertIn("Using <strong>Lightning Bolt</strong> as the reference art.", text)
        self.assertIn("Showing cards visually similar to <strong>Lightning Bolt</strong>", text)
        self.assertIn('name="reference_card_id" value="bolt"', text)
        self.assertIn(
            "find_similar_card_art(card_id=&#34;bolt&#34;, top_k=9, set_codes=[&#39;lea&#39;], min_score=0.20)",
            text,
        )
        similar_art_mock.assert_called_once_with(
            card_id="bolt",
            top_k=9,
            set_codes=["lea"],
            min_score=0.2,
        )

    def test_art_search_upload_invokes_similar_image_query(self):
        self._mark_image_index_fresh(set_codes=["lea"])

        with patch(
            "mtg_card_intel.web.app.find_cards_by_similar_image",
            return_value=[
                CardMatch(
                    card=self.store.fetch_card_by_id("bolt"),
                    score=0.67,
                    mode="image_similarity",
                    explanation="Image similarity match with cosine-derived score 0.670 from art_crop",
                )
            ],
        ) as similar_image_mock:
            response = self.client.post(
                "/art-search",
                data={
                    "search_mode": "upload",
                    "set_codes": "LEA",
                    "top_k": "9",
                    "image_min_score": "0.20",
                    "show_match_details": "1",
                },
                files={
                    "reference_image": ("reference-cat.jpg", b"fake-image-bytes", "image/jpeg")
                },
            )

        self.assertEqual(response.status_code, 200)
        text = response.text
        self.assertIn("Uploaded image", text)
        self.assertIn("reference-cat.jpg", text)
        self.assertIn("data:image/jpeg;base64,", text)
        self.assertIn("0.67", text)
        self.assertIn("Image similarity match with cosine-derived score 0.670", text)
        self.assertIn(
            "find_cards_by_similar_image(query_image_path=&#34;uploaded_reference_image&#34;, top_k=9, set_codes=[&#39;lea&#39;], min_score=0.20)",
            text,
        )
        called_kwargs = similar_image_mock.call_args.kwargs
        self.assertEqual(called_kwargs["top_k"], 9)
        self.assertEqual(called_kwargs["set_codes"], ["lea"])
        self.assertEqual(called_kwargs["min_score"], 0.2)
        self.assertTrue(str(called_kwargs["query_image_path"]).endswith(".jpg"))

    def test_art_search_upload_clears_stale_text_query(self):
        self._mark_image_index_fresh(set_codes=["lea"])

        with patch(
            "mtg_card_intel.web.app.find_cards_by_similar_image",
            return_value=[],
        ) as similar_image_mock:
            response = self.client.post(
                "/art-search",
                data={
                    "search_mode": "upload",
                    "query": "cat in the art",
                    "set_codes": "LEA",
                    "top_k": "9",
                },
                files={
                    "reference_image": ("reference-cat.jpg", b"fake-image-bytes", "image/jpeg")
                },
            )

        self.assertEqual(response.status_code, 200)
        self.assertIn('id="query"', response.text)
        self.assertIn('value=""', response.text)
        called_kwargs = similar_image_mock.call_args.kwargs
        self.assertEqual(called_kwargs["set_codes"], ["lea"])

    def test_art_search_upload_handles_unsupported_image_format(self):
        self._mark_image_index_fresh(set_codes=["lea"])

        with patch(
            "mtg_card_intel.web.app.find_cards_by_similar_image",
            side_effect=ValueError(
                "Unsupported or unreadable reference image. Received .heic and could not decode it locally. Please convert it to JPEG or PNG and try again."
            ),
        ):
            response = self.client.post(
                "/art-search",
                data={
                    "search_mode": "upload",
                    "set_codes": "LEA",
                    "top_k": "9",
                },
                files={
                    "reference_image": ("reference-photo.heic", b"fake-heic-bytes", "image/heic")
                },
            )

        self.assertEqual(response.status_code, 200)
        self.assertIn("Please convert it to JPEG or PNG and try again.", response.text)

    def test_art_search_upload_requires_file(self):
        self._mark_image_index_fresh(set_codes=["lea"])

        response = self.client.post(
            "/art-search",
            data={
                "search_mode": "upload",
                "set_codes": "LEA",
                "top_k": "9",
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertIn("Upload mode requires a reference image file.", response.text)

    def test_search_page_renders_matching_cards(self):
        response = self.client.get(
            "/search",
            params={"query_mode": "name", "query": "Lightning Bolt", "top_k": 3},
        )

        self.assertEqual(response.status_code, 200)
        text = response.text
        self.assertIn("Image corpus status", text)
        self.assertIn("System status", text)
        self.assertIn("Exact words from the rules text", text)
        self.assertIn("Same idea, different wording", text)
        self.assertIn("Card name: direct lookup by title.", text)
        self.assertIn("Filters", text)
        self.assertIn("Advanced", text)
        self.assertIn("Results per page", text)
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
        self.assertIn(
            "/art-search?reference_card_id=bolt&amp;set_codes=LEA",
            text,
        )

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
        self.assertIn("Rules text: exact words from the card's Oracle text.", text)

    def test_search_page_defaults_to_six_results_per_page(self):
        response = self.client.get("/search")

        self.assertEqual(response.status_code, 200)
        self.assertIn('name="top_k"', response.text)
        self.assertIn('value="6"', response.text)
        self.assertIn("Results per page", response.text)

    def test_search_page_shows_next_link_when_more_results_exist(self):
        matches = [
            CardMatch(
                card=self.store.fetch_card_by_id("bolt"),
                score=1.0 - (index * 0.01),
                mode="oracle",
                explanation=f"match {index}",
            )
            for index in range(13)
        ]

        with patch("mtg_card_intel.web.app.find_cards", return_value=matches) as find_cards_mock:
            response = self.client.get(
                "/search",
                params={"query_mode": "oracle", "query": "destroy target creature"},
            )

        self.assertEqual(response.status_code, 200)
        text = response.text
        self.assertIn("6 shown · Page 1", text)
        self.assertIn("Next 6", text)
        self.assertIn("page=2", text)
        find_cards_mock.assert_called_once_with(
            oracle="destroy target creature",
            top_k=24,
            set_codes=[],
        )

    def test_search_page_shows_previous_and_next_links_on_middle_page(self):
        matches = [
            CardMatch(
                card=self.store.fetch_card_by_id("bolt"),
                score=1.0 - (index * 0.01),
                mode="oracle",
                explanation=f"match {index}",
            )
            for index in range(20)
        ]

        with patch("mtg_card_intel.web.app.find_cards", return_value=matches) as find_cards_mock:
            response = self.client.get(
                "/search",
                params={"query_mode": "oracle", "query": "destroy target creature", "page": 2},
            )

        self.assertEqual(response.status_code, 200)
        text = response.text
        self.assertIn("6 shown · Page 2", text)
        self.assertIn("Previous 6", text)
        self.assertIn("Next 6", text)
        self.assertIn("page=3", text)
        self.assertIn("query=destroy+target+creature", text)
        find_cards_mock.assert_called_once_with(
            oracle="destroy target creature",
            top_k=24,
            set_codes=[],
        )

    def test_search_page_passes_cached_image_filter_into_oracle_retrieval(self):
        oracle_match = CardMatch(
            card=self.store.fetch_card_by_id("bolt"),
            score=1.0,
            mode="oracle",
            explanation="Exact Oracle text match.",
        )

        with patch(
            "mtg_card_intel.web.app.find_cards",
            return_value=[oracle_match],
        ) as find_cards_mock:
            response = self.client.get(
                "/search",
                params={
                    "query_mode": "oracle",
                    "query": "destroy target creature",
                    "top_k": 5,
                    "has_image_only": "1",
                },
            )

        self.assertEqual(response.status_code, 200)
        find_cards_mock.assert_called_once_with(
            oracle="destroy target creature",
            top_k=20,
            set_codes=[],
            has_image=True,
        )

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
        self.assertIn("Concept search: similar meaning, even with different wording.", text)
        find_cards_mock.assert_called_once_with(
            semantic="kill any monster",
            top_k=12,
            set_codes=[],
        )

    def test_search_page_renders_mtg_lingo_toggle_for_semantic_mode(self):
        mark_text_index_fresh(
            provider="fake",
            indexed_count=3,
            source_run_id=1,
            bulk_type="default_cards",
            bulk_updated_at="2026-10-26T12:00:00+00:00",
            settings=self.settings,
        )

        with patch("mtg_card_intel.web.app.find_cards", return_value=[]):
            response = self.client.get(
                "/search",
                params={"query_mode": "semantic", "query": "blink creatures"},
            )

        self.assertEqual(response.status_code, 200)
        text = response.text
        self.assertIn("Interpret MTG slang", text)
        self.assertIn('name="normalize_mtg_lingo"', text)
        self.assertIn("mana dork", text)

    def test_search_page_semantic_toggle_passes_normalize_flag(self):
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
                    "query": "blink creatures",
                    "normalize_mtg_lingo": "1",
                    "top_k": 5,
                },
            )

        self.assertEqual(response.status_code, 200)
        self.assertIn(
            "find_cards(semantic=&#34;blink creatures&#34;, top_k=5, normalize_mtg_lingo=True)",
            response.text,
        )
        find_cards_mock.assert_called_once_with(
            semantic="blink creatures",
            top_k=20,
            set_codes=[],
            normalize_mtg_lingo=True,
        )

    def test_search_page_semantic_defaults_mtg_lingo_on(self):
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
                    "query": "blink creatures",
                    "top_k": 5,
                },
            )

        self.assertEqual(response.status_code, 200)
        self.assertIn(
            "find_cards(semantic=&#34;blink creatures&#34;, top_k=5, normalize_mtg_lingo=True)",
            response.text,
        )
        find_cards_mock.assert_called_once_with(
            semantic="blink creatures",
            top_k=20,
            set_codes=[],
            normalize_mtg_lingo=True,
        )

    def test_search_page_semantic_query_shows_interpretation_panel_when_lingo_is_off(self):
        mark_text_index_fresh(
            provider="fake",
            indexed_count=3,
            source_run_id=1,
            bulk_type="default_cards",
            bulk_updated_at="2026-10-26T12:00:00+00:00",
            settings=self.settings,
        )

        with patch("mtg_card_intel.web.app.find_cards", return_value=[]):
            response = self.client.get(
                "/search",
                params={
                    "query_mode": "semantic",
                    "query": "kill any monster",
                    "normalize_mtg_lingo": "0",
                    "top_k": 5,
                },
            )

        self.assertEqual(response.status_code, 200)
        text = response.text
        self.assertIn("Query interpretation", text)
        self.assertIn("Original query", text)
        self.assertIn("Concept query used", text)
        self.assertIn("MTG slang interpretation is off.", text)
        self.assertIn("kill any monster", text)

    def test_search_page_semantic_query_shows_lingo_interpretation_details(self):
        mark_text_index_fresh(
            provider="fake",
            indexed_count=3,
            source_run_id=1,
            bulk_type="default_cards",
            bulk_updated_at="2026-10-26T12:00:00+00:00",
            settings=self.settings,
        )

        with patch("mtg_card_intel.web.app.find_cards", return_value=[]):
            response = self.client.get(
                "/search",
                params={
                    "query_mode": "semantic",
                    "query": "blink creatures",
                    "normalize_mtg_lingo": "1",
                    "show_explanations": "1",
                    "top_k": 5,
                },
            )

        self.assertEqual(response.status_code, 200)
        text = response.text
        self.assertIn("Query interpretation", text)
        self.assertIn("MTG slang normalization applied.", text)
        self.assertIn("Detected MTG slang", text)
        self.assertIn("blink", text)
        self.assertIn("exile and return a permanent", text)
        self.assertIn("matched alias", text)

    def test_search_page_name_mode_ignores_mtg_lingo_flag(self):
        with patch("mtg_card_intel.web.app.find_cards", return_value=[]) as find_cards_mock:
            response = self.client.get(
                "/search",
                params={
                    "query_mode": "name",
                    "query": "Lightning Bolt",
                    "normalize_mtg_lingo": "1",
                    "top_k": 5,
                },
            )

        self.assertEqual(response.status_code, 200)
        self.assertNotIn("normalize_mtg_lingo=True", response.text)
        find_cards_mock.assert_called_once_with(
            name="Lightning Bolt",
            top_k=20,
            set_codes=[],
        )

    def test_search_page_oracle_mode_ignores_mtg_lingo_flag(self):
        with patch("mtg_card_intel.web.app.find_cards", return_value=[]) as find_cards_mock:
            response = self.client.get(
                "/search",
                params={
                    "query_mode": "oracle",
                    "query": "destroy target creature",
                    "normalize_mtg_lingo": "1",
                    "top_k": 5,
                },
            )

        self.assertEqual(response.status_code, 200)
        self.assertNotIn("normalize_mtg_lingo=True", response.text)
        find_cards_mock.assert_called_once_with(
            oracle="destroy target creature",
            top_k=20,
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
            top_k=12,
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
        self.assertIn("uv run scraifall index text --ensure", text)
        self.assertIn("uv run scraifall index text --rebuild", text)
        self.assertIn("Model loaded in web process", text)

    def test_search_page_rejects_name_and_oracle_together(self):
        response = self.client.get(
            "/search",
            params={"name": "Lightning Bolt", "oracle": "damage"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertIn(
            "Use either card name, Rules text, or Concept search",
            response.text,
        )

    def test_search_page_rejects_semantic_with_other_query_modes(self):
        response = self.client.get(
            "/search",
            params={"oracle": "damage", "semantic": "kill any monster"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertIn(
            "Use either card name, Rules text, or Concept search",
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

    def test_has_image_only_filter_hides_cards_without_cached_local_images(self):
        response = self.client.get(
            "/search",
            params={"name": "Unsummon", "has_image_only": "1"},
        )

        self.assertEqual(response.status_code, 200)
        text = response.text
        self.assertNotIn('/cards/unsummon', text)
        self.assertIn("No matching cards found", text)

    def test_search_page_shows_image_corpus_note_for_missing_images(self):
        response = self.client.get("/search", params={"name": "Unsummon", "top_k": 3})

        self.assertEqual(response.status_code, 200)
        text = response.text
        self.assertIn("Unsummon", text)
        self.assertIn(
            "This card has image metadata, but its local cached image is not available in the current corpus.",
            text,
        )

    def test_card_detail_page_renders_card_metadata(self):
        response = self.client.get("/cards/bolt")

        self.assertEqual(response.status_code, 200)
        text = response.text
        self.assertIn("Lightning Bolt", text)
        self.assertIn("/cached-images/bolt/bolt_root_normal.jpg", text)
        self.assertIn("Rules text:", text)
        self.assertIn("Scryfall ID", text)
        self.assertIn("Back to search", text)
        self.assertIn(
            "/art-search?reference_card_id=bolt&amp;set_codes=LEA",
            text,
        )
        self.assertIn("Find similar art", text)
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
