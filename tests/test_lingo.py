import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from mtg_card_intel.config import Settings, configure_settings
from mtg_card_intel.lingo import get_mtg_lingo_entries, normalize_mtg_query
from mtg_card_intel.normalize import build_search_text
from mtg_card_intel.retrieval import find_card_by_name, find_cards
from mtg_card_intel.storage import SQLiteStore


class LingoNormalizationTests(unittest.TestCase):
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
        self.store.replace_cards(
            [
                {
                    "scryfall_id": "wrath-card",
                    "oracle_id": "o-wrath",
                    "name": "Wrath Test",
                    "mana_cost": "{2}{W}{W}",
                    "cmc": 4,
                    "type_line": "Sorcery",
                    "oracle_text": "Destroy all creatures.",
                    "search_text": build_search_text(
                        {
                            "name": "Wrath Test",
                            "type_line": "Sorcery",
                            "oracle_text": "Destroy all creatures.",
                            "keywords": [],
                            "colors": ["W"],
                            "color_identity": ["W"],
                            "rarity": "rare",
                            "set": "lea",
                            "layout": "normal",
                        }
                    ),
                    "colors": ["W"],
                    "color_identity": ["W"],
                    "keywords": [],
                    "legalities": {"commander": "legal"},
                    "set_code": "lea",
                    "collector_number": "1",
                    "rarity": "rare",
                    "layout": "normal",
                    "image_status": "highres_scan",
                    "released_at": "1993-08-05",
                    "flavor_text": None,
                    "has_image": False,
                    "metadata": {},
                },
                {
                    "scryfall_id": "noise-card",
                    "oracle_id": "o-noise",
                    "name": "Noise Test",
                    "mana_cost": "{3}{G}",
                    "cmc": 4,
                    "type_line": "Creature — Beast",
                    "oracle_text": "Whenever this creature attacks, destroy target artifact.",
                    "search_text": build_search_text(
                        {
                            "name": "Noise Test",
                            "type_line": "Creature — Beast",
                            "oracle_text": "Whenever this creature attacks, destroy target artifact.",
                            "keywords": [],
                            "colors": ["G"],
                            "color_identity": ["G"],
                            "rarity": "uncommon",
                            "set": "lea",
                            "layout": "normal",
                        }
                    ),
                    "colors": ["G"],
                    "color_identity": ["G"],
                    "keywords": [],
                    "legalities": {"commander": "legal"},
                    "set_code": "lea",
                    "collector_number": "2",
                    "rarity": "uncommon",
                    "layout": "normal",
                    "image_status": "highres_scan",
                    "released_at": "1993-08-05",
                    "flavor_text": None,
                    "has_image": False,
                    "metadata": {},
                },
                {
                    "scryfall_id": "blink-card",
                    "oracle_id": "o-blink",
                    "name": "Blink Test",
                    "mana_cost": "{1}{W}",
                    "cmc": 2,
                    "type_line": "Instant",
                    "oracle_text": "Exile target creature, then return it to the battlefield under its owner's control.",
                    "search_text": build_search_text(
                        {
                            "name": "Blink Test",
                            "type_line": "Instant",
                            "oracle_text": "Exile target creature, then return it to the battlefield under its owner's control.",
                            "keywords": [],
                            "colors": ["W"],
                            "color_identity": ["W"],
                            "rarity": "common",
                            "set": "lea",
                            "layout": "normal",
                        }
                    ),
                    "colors": ["W"],
                    "color_identity": ["W"],
                    "keywords": [],
                    "legalities": {"commander": "legal"},
                    "set_code": "lea",
                    "collector_number": "3",
                    "rarity": "common",
                    "layout": "normal",
                    "image_status": "highres_scan",
                    "released_at": "1993-08-05",
                    "flavor_text": None,
                    "has_image": False,
                    "metadata": {},
                },
            ],
            [],
            [],
        )

    def tearDown(self):
        self.tempdir.cleanup()

    def test_no_match_passthrough(self):
        normalized = normalize_mtg_query("find cheap white removal")

        self.assertEqual(normalized.detected_concepts, [])
        self.assertEqual(normalized.normalized_query, "find cheap white removal")
        self.assertEqual(normalized.semantic_query, "find cheap white removal")
        self.assertEqual(normalized.lexical_expansions, [])

    def test_single_lingo_term_rewrite(self):
        normalized = normalize_mtg_query("cheap wrath in white")

        self.assertEqual(normalized.detected_concepts, ["mass_removal"])
        self.assertEqual(normalized.normalized_query, "cheap board wipe in white")
        self.assertIn("clear the battlefield", normalized.semantic_query)
        self.assertIn("destroy all creatures", normalized.lexical_expansions)

    def test_multiple_concepts_in_one_query(self):
        normalized = normalize_mtg_query("blink and reanimate value creatures")

        self.assertEqual(
            normalized.detected_concepts,
            ["temporary_exile_return", "graveyard_reanimation"],
        )
        self.assertIn("blink", normalized.normalized_query)
        self.assertIn("reanimation", normalized.normalized_query)
        self.assertIn("reuse enters-the-battlefield effects", normalized.semantic_query)
        self.assertIn("from the graveyard", normalized.semantic_query)

    def test_longest_match_wins_for_mana_dork(self):
        normalized = normalize_mtg_query("good mana dorks")

        self.assertEqual(normalized.detected_concepts, ["mana_creature"])
        self.assertEqual(normalized.normalized_query, "good mana creatures")
        self.assertTrue(any("mana dorks" in note for note in normalized.debug_notes))

    def test_disabled_concepts_are_ignored(self):
        disabled = {entry.concept_id for entry in get_mtg_lingo_entries(include_disabled=True) if not entry.enabled}
        normalized = normalize_mtg_query("burn spells and a voltron finisher")

        self.assertTrue({"direct_damage", "tall_single_threat"}.issubset(disabled))
        self.assertEqual(normalized.detected_concepts, [])
        self.assertEqual(normalized.normalized_query, "burn spells and a voltron finisher")

    def test_semantic_query_helper_rewrites_expected_terms(self):
        expectations = {
            "cheap wrath": "board wipe",
            "good mana dorks": "mana creatures",
            "blink value": "blink",
            "aristocrats payoff": "aristocrats",
            "loot cards": "draw then discard",
            "rummage spells": "discard then draw",
        }
        for raw_query, expected_fragment in expectations.items():
            with self.subTest(raw_query=raw_query):
                normalized = normalize_mtg_query(raw_query)
                self.assertIn(expected_fragment, normalized.semantic_query)

    def test_find_cards_semantic_uses_normalized_query_when_enabled(self):
        with patch(
            "mtg_card_intel.retrieval.semantic_query",
            return_value={"ids": [[]], "distances": [[]], "documents": [[]]},
        ) as semantic_query_mock:
            find_cards(
                semantic="cheap wrath in white",
                normalize_mtg_lingo=True,
                settings=self.settings,
            )

        semantic_query_mock.assert_called_once()
        self.assertIn("cheap board wipe in white", semantic_query_mock.call_args.args[0])
        self.assertIn("clear the battlefield", semantic_query_mock.call_args.args[0])

    def test_find_cards_semantic_uses_lingo_lexical_expansions_in_live_retrieval(self):
        with patch(
            "mtg_card_intel.retrieval.semantic_query",
            return_value={"ids": [[]], "distances": [[]], "documents": [[]]},
        ):
            results = find_cards(
                semantic="board wipe",
                normalize_mtg_lingo=True,
                top_k=5,
                settings=self.settings,
            )

        self.assertEqual(len(results), 1)
        self.assertEqual(results[0].card.name, "Wrath Test")
        self.assertIn("destroy all creatures", results[0].explanation or "")
        self.assertIn("mass-removal concept boost applied", results[0].explanation or "")
        self.assertIn("lingo-normalized query='board wipe'", results[0].explanation or "")

    def test_board_wipe_lexical_hits_outrank_weak_semantic_neighbors(self):
        with patch(
            "mtg_card_intel.retrieval.semantic_query",
            return_value={
                "ids": [["noise-card"]],
                "distances": [[0.48]],
                "documents": [["creature that destroys things"]],
            },
        ):
            results = find_cards(
                semantic="board wipe",
                normalize_mtg_lingo=True,
                top_k=2,
                settings=self.settings,
            )

        self.assertEqual([match.card.name for match in results], ["Wrath Test", "Noise Test"])
        self.assertGreater(results[0].score, results[1].score)
        self.assertIn("Oracle-text lingo hits=", results[0].explanation or "")
        self.assertIn("mass-removal concept boost applied", results[0].explanation or "")
        self.assertEqual((results[0].explanation or "").count("lingo-normalized query='board wipe'"), 1)

    def test_blink_lingo_handles_apostrophe_lexical_phrase(self):
        with patch(
            "mtg_card_intel.retrieval.semantic_query",
            return_value={"ids": [[]], "distances": [[]], "documents": [[]]},
        ):
            results = find_cards(
                semantic="blink creatures",
                normalize_mtg_lingo=True,
                top_k=5,
                settings=self.settings,
            )

        self.assertEqual(results[0].card.name, "Blink Test")
        self.assertIn("under its owner's control", results[0].explanation or "")

    def test_find_cards_semantic_passthrough_when_normalization_disabled(self):
        with patch(
            "mtg_card_intel.retrieval.semantic_query",
            return_value={"ids": [[]], "distances": [[]], "documents": [[]]},
        ) as semantic_query_mock:
            find_cards(
                semantic="cheap wrath in white",
                normalize_mtg_lingo=False,
                settings=self.settings,
            )

        semantic_query_mock.assert_called_once_with(
            "cheap wrath in white",
            top_k=50,
            where=None,
            provider="local",
            settings=self.settings,
        )

    def test_find_cards_name_and_oracle_paths_are_unchanged(self):
        named = find_card_by_name("Wrath Test", settings=self.settings)
        semantic_query_mock = patch(
            "mtg_card_intel.retrieval.semantic_query",
            return_value={"ids": [[]], "distances": [[]], "documents": [[]]},
        )
        with semantic_query_mock as mock_call:
            oracle_results = find_cards(
                oracle="destroy all creatures",
                normalize_mtg_lingo=True,
                settings=self.settings,
            )

        self.assertEqual(named.name, "Wrath Test")
        self.assertEqual(len(oracle_results), 1)
        mock_call.assert_not_called()
