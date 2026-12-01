import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from mtg_card_intel.config import Settings, configure_settings
from mtg_card_intel.embeddings import EmbeddingProvider
from mtg_card_intel.index_state import mark_text_index_stale
from mtg_card_intel.normalize import build_embedding_text, build_search_text
from mtg_card_intel.retrieval import (
    by_hybrid,
    by_name,
    by_text_semantics,
    build_image_index,
    ensure_image_index,
    ensure_text_index,
    find_card_by_name,
    find_cards,
    find_cards_by_art_tag,
    find_cards_by_image_query,
    find_cards_by_similar_image,
    find_similar_card_art,
)
from mtg_card_intel.storage import SQLiteStore, connect


class FakeCollection:
    def __init__(self):
        self.docs = {}
        self.metadatas = {}
        self.last_where = None

    def upsert(self, ids, documents, metadatas=None, embeddings=None):
        for index, (idx, doc) in enumerate(zip(ids, documents)):
            self.docs[idx] = doc
            if metadatas is not None:
                self.metadatas[idx] = metadatas[index]

    def query(self, query_texts=None, query_embeddings=None, n_results=10, where=None):
        self.last_where = where
        query = query_texts[0] if query_texts else ""
        if query_embeddings is not None or "kill" in query.lower() or "destroy" in query.lower():
            candidate_ids = ["murder-new", "healer"]
            candidate_distances = [0.1, 0.7]
        else:
            candidate_ids = ["healer", "murder-new"]
            candidate_distances = [0.2, 0.8]
        filtered = [
            (card_id, distance)
            for card_id, distance in zip(candidate_ids, candidate_distances)
            if self._matches_where(card_id, where)
        ][:n_results]
        ids = [[card_id for card_id, _ in filtered]]
        distances = [[distance for _, distance in filtered]]
        documents = [[self.docs.get(card_id, "") for card_id, _ in filtered]]
        return {"ids": ids, "distances": distances, "documents": documents}

    def delete(self, where=None):
        self.docs.clear()
        self.metadatas.clear()

    def _matches_where(self, card_id, where):
        if where is None:
            return True
        metadata = self.metadatas.get(card_id, {})
        if "$or" in where:
            return any(self._matches_metadata(metadata, clause) for clause in where["$or"])
        return self._matches_metadata(metadata, where)

    @staticmethod
    def _matches_metadata(metadata, clause):
        return all(metadata.get(key) == value for key, value in clause.items())


class FakeClient:
    def __init__(self):
        self.collection = FakeCollection()

    def get_or_create_collection(self, name, **kwargs):
        return self.collection


class FakeProvider(EmbeddingProvider):
    name = "fake"

    def __init__(self):
        self.calls = []

    def embed_documents(self, texts):
        self.calls.append(list(texts))
        return [[1.0, 0.0] for _ in texts]

    def embed_query(self, text):
        return [1.0, 0.0]


class FakeImageCollection:
    def __init__(self):
        self.embeddings = {}
        self.metadatas = {}
        self.documents = {}
        self.last_where = None

    def upsert(self, ids, documents=None, metadatas=None, embeddings=None):
        for index, image_id in enumerate(ids):
            self.embeddings[image_id] = embeddings[index]
            self.metadatas[image_id] = (metadatas or [{}])[index]
            self.documents[image_id] = (documents or [""])[index]

    def query(self, query_embeddings=None, n_results=10, where=None, include=None):
        del include
        self.last_where = where
        query_vector = query_embeddings[0]
        ranked = []
        for image_id, embedding in self.embeddings.items():
            metadata = self.metadatas.get(image_id, {})
            if not self._matches_where(metadata, where):
                continue
            score = sum(float(left) * float(right) for left, right in zip(query_vector, embedding))
            ranked.append((image_id, max(0.0, 1.0 - score), metadata))
        ranked.sort(key=lambda item: item[1])
        ranked = ranked[:n_results]
        return {
            "ids": [[image_id for image_id, _, _ in ranked]],
            "distances": [[distance for _, distance, _ in ranked]],
            "metadatas": [[metadata for _, _, metadata in ranked]],
        }

    def delete(self, where=None):
        if where is None:
            self.embeddings.clear()
            self.metadatas.clear()
            self.documents.clear()
            return
        matching_ids = [
            image_id
            for image_id, metadata in self.metadatas.items()
            if self._matches_where(metadata, where)
        ]
        for image_id in matching_ids:
            self.embeddings.pop(image_id, None)
            self.metadatas.pop(image_id, None)
            self.documents.pop(image_id, None)

    def _matches_where(self, metadata, where):
        if where is None:
            return True
        if "$and" in where:
            return all(self._matches_where(metadata, clause) for clause in where["$and"])
        if "$or" in where:
            return any(self._matches_where(metadata, clause) for clause in where["$or"])
        return all(metadata.get(key) == value for key, value in where.items())


class FakeImageClient:
    def __init__(self):
        self.collection = FakeImageCollection()

    def get_or_create_collection(self, name, **kwargs):
        del name, kwargs
        return self.collection


class FakeImageProvider:
    name = "fake_image"
    model_name = "fake-image-model"

    def embed_images(self, paths):
        vectors = []
        for path in paths:
            normalized = Path(path).name.lower()
            if "cat" in normalized:
                vectors.append([1.0, 0.0])
            elif "blade" in normalized:
                vectors.append([0.0, 1.0])
            else:
                vectors.append([0.5, 0.5])
        return vectors

    def embed_query(self, text):
        normalized = text.lower()
        if "cat" in normalized:
            return [1.0, 0.0]
        if "blade" in normalized or "knife" in normalized:
            return [0.0, 1.0]
        return [0.5, 0.5]


class RetrievalTests(unittest.TestCase):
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
        cards = [
            {
                "scryfall_id": "murder-old",
                "oracle_id": "o1",
                "name": "Murder",
                "mana_cost": "{1}{B}{B}",
                "cmc": 3,
                "type_line": "Instant",
                "oracle_text": "Destroy target creature.",
                "search_text": build_search_text(
                    {
                        "name": "Murder",
                        "type_line": "Instant",
                        "oracle_text": "Destroy target creature.",
                        "keywords": [],
                        "colors": ["B"],
                        "color_identity": ["B"],
                        "rarity": "common",
                        "set": "m13",
                        "layout": "normal",
                    }
                ),
                "colors": ["B"],
                "color_identity": ["B"],
                "keywords": [],
                "legalities": {"modern": "legal"},
                "set_code": "m13",
                "collector_number": "101",
                "rarity": "common",
                "layout": "normal",
                "image_status": "highres_scan",
                "released_at": "2012-07-13",
                "flavor_text": None,
                "has_image": True,
                "metadata": {},
            },
            {
                "scryfall_id": "murder-new",
                "oracle_id": "o1",
                "name": "Murder",
                "mana_cost": "{1}{B}{B}",
                "cmc": 3,
                "type_line": "Instant",
                "oracle_text": "Destroy target creature.",
                "search_text": build_search_text(
                    {
                        "name": "Murder",
                        "type_line": "Instant",
                        "oracle_text": "Destroy target creature.",
                        "keywords": [],
                        "colors": ["B"],
                        "color_identity": ["B"],
                        "rarity": "uncommon",
                        "set": "fdn",
                        "layout": "normal",
                    }
                ),
                "colors": ["B"],
                "color_identity": ["B"],
                "keywords": [],
                "legalities": {"modern": "legal"},
                "set_code": "fdn",
                "collector_number": "101",
                "rarity": "uncommon",
                "layout": "normal",
                "image_status": "highres_scan",
                "released_at": "2024-07-13",
                "flavor_text": None,
                "has_image": True,
                "metadata": {},
            },
            {
                "scryfall_id": "healer",
                "oracle_id": "o2",
                "name": "Soul Warden",
                "mana_cost": "{W}",
                "cmc": 1,
                "type_line": "Creature — Human Cleric",
                "oracle_text": "Whenever another creature enters, you gain 1 life.",
                "search_text": build_search_text(
                    {
                        "name": "Soul Warden",
                        "type_line": "Creature — Human Cleric",
                        "oracle_text": "Whenever another creature enters, you gain 1 life.",
                        "keywords": [],
                        "colors": ["W"],
                        "color_identity": ["W"],
                        "rarity": "uncommon",
                        "set": "10e",
                        "layout": "normal",
                    }
                ),
                "colors": ["W"],
                "color_identity": ["W"],
                "keywords": [],
                "legalities": {"modern": "legal"},
                "set_code": "10e",
                "collector_number": "38",
                "rarity": "uncommon",
                "layout": "normal",
                "image_status": "highres_scan",
                "released_at": "2007-07-13",
                "flavor_text": None,
                "has_image": True,
                "metadata": {},
            },
            {
                "scryfall_id": "suleiman-test",
                "oracle_id": "o3",
                "name": "King Suleiman Test",
                "mana_cost": "{W}{W}",
                "cmc": 2,
                "type_line": "Creature — Human Noble",
                "oracle_text": "{T}: Destroy target Djinn or Efreet.",
                "search_text": build_search_text(
                    {
                        "name": "King Suleiman Test",
                        "type_line": "Creature — Human Noble",
                        "oracle_text": "{T}: Destroy target Djinn or Efreet.",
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
                "legalities": {"legacy": "legal"},
                "set_code": "lea",
                "collector_number": "19",
                "rarity": "rare",
                "layout": "normal",
                "image_status": "highres_scan",
                "released_at": "1993-08-05",
                "flavor_text": None,
                "has_image": False,
                "metadata": {},
            },
        ]
        cat_image = self.settings.images_dir / "healer_cat_art_crop.jpg"
        blade_old_image = self.settings.images_dir / "murder_old_blade_art_crop.jpg"
        blade_new_image = self.settings.images_dir / "murder_new_blade_art_crop.jpg"
        for image_path in [cat_image, blade_old_image, blade_new_image]:
            image_path.parent.mkdir(parents=True, exist_ok=True)
            image_path.write_bytes(b"fake-image-bytes")

        images = [
            {
                "image_id": "healer-art",
                "card_id": "healer",
                "face_index": None,
                "image_version": "art_crop",
                "remote_url": "https://example.invalid/healer-art.jpg",
                "local_path": str(cat_image),
                "status": "downloaded",
                "downloaded_at": "2026-10-27T00:00:00+00:00",
            },
            {
                "image_id": "murder-old-art",
                "card_id": "murder-old",
                "face_index": None,
                "image_version": "art_crop",
                "remote_url": "https://example.invalid/murder-old-art.jpg",
                "local_path": str(blade_old_image),
                "status": "downloaded",
                "downloaded_at": "2026-10-27T00:00:00+00:00",
            },
            {
                "image_id": "murder-new-art",
                "card_id": "murder-new",
                "face_index": None,
                "image_version": "art_crop",
                "remote_url": "https://example.invalid/murder-new-art.jpg",
                "local_path": str(blade_new_image),
                "status": "downloaded",
                "downloaded_at": "2026-10-27T00:00:00+00:00",
            },
            {
                "image_id": "murder-new-normal",
                "card_id": "murder-new",
                "face_index": None,
                "image_version": "normal",
                "remote_url": "https://example.invalid/murder-new-normal.jpg",
                "local_path": "",
                "status": "missing",
                "downloaded_at": None,
            },
            {
                "image_id": "healer-art-missing",
                "card_id": "healer",
                "face_index": 1,
                "image_version": "art_crop",
                "remote_url": "https://example.invalid/healer-art-missing.jpg",
                "local_path": "",
                "status": "missing",
                "downloaded_at": None,
            },
        ]
        self.store.replace_cards(cards, [], images)
        self.store.upsert_tags("art", [("healer", "cat", "test")])

    def tearDown(self):
        self.tempdir.cleanup()

    def test_find_card_by_name_and_partial_matches(self):
        exact = find_card_by_name("Murder", settings=self.settings)
        fuzzy = find_card_by_name("Murdre", settings=self.settings)
        partial = by_name("Soul", settings=self.settings)
        self.assertEqual(exact.name, "Murder")
        self.assertEqual(exact.released_at, "2012-07-13")
        self.assertEqual(fuzzy.name, "Murder")
        self.assertTrue(any(match.card.name == "Soul Warden" for match in partial))

    def test_semantic_and_hybrid_queries_return_deduped_first_printing(self):
        fake_client = FakeClient()
        with patch("mtg_card_intel.embeddings.get_chroma_client", return_value=fake_client):
            from mtg_card_intel.retrieval import build_text_index

            provider = FakeProvider()
            build_text_index(provider=provider, rebuild=True, settings=self.settings)
            semantic = by_text_semantics(
                "kill any monster",
                top_k=5,
                min_score=0.2,
                provider=provider,
                settings=self.settings,
            )
            hybrid = by_hybrid(
                "destroy target creature",
                filters={"colors": ["B"], "cmc_max": 3},
                top_k=5,
                min_score=0.2,
                provider=provider,
                settings=self.settings,
            )

        self.assertEqual(semantic[0].card.name, "Murder")
        self.assertEqual(semantic[0].card.released_at, "2012-07-13")
        self.assertEqual(len({match.card.oracle_id for match in semantic}), len(semantic))
        self.assertEqual(hybrid[0].card.name, "Murder")
        self.assertEqual(hybrid[0].card.released_at, "2012-07-13")
        self.assertEqual(len({match.card.oracle_id for match in hybrid}), len(hybrid))

    def test_semantic_search_pushes_set_filter_into_chroma(self):
        fake_client = FakeClient()
        with patch("mtg_card_intel.embeddings.get_chroma_client", return_value=fake_client):
            from mtg_card_intel.retrieval import build_text_index

            provider = FakeProvider()
            build_text_index(provider=provider, rebuild=True, settings=self.settings)
            semantic = by_text_semantics(
                "help creature",
                filters={"set_codes": ["10e"]},
                top_k=5,
                min_score=0.1,
                provider=provider,
                settings=self.settings,
            )

        self.assertEqual(fake_client.collection.last_where, {"set_code": "10e"})
        self.assertEqual([match.card.scryfall_id for match in semantic], ["healer"])

    def test_build_image_index_and_image_query_return_deduped_cards(self):
        fake_client = FakeImageClient()
        fake_provider = FakeImageProvider()
        with patch("mtg_card_intel.embeddings.get_chroma_client", return_value=fake_client):
            report = build_image_index(
                image_version="art_crop",
                rebuild=True,
                verbose=False,
                settings=self.settings,
                provider=fake_provider,
            )
            matches = find_cards_by_image_query(
                "card with a cat in the art",
                top_k=5,
                min_score=0.2,
                settings=self.settings,
                provider=fake_provider,
            )

        self.assertEqual(report.collection_name, self.settings.art_collection_name)
        self.assertEqual(report.indexed_count, 3)
        self.assertEqual(matches[0].card.scryfall_id, "healer")
        self.assertEqual(matches[0].mode, "image_semantic")
        with connect(self.settings.database_path) as conn:
            run_row = conn.execute(
                "SELECT indexed_count, skipped_count, failed_count FROM image_index_runs ORDER BY id DESC LIMIT 1"
            ).fetchone()
        self.assertEqual(
            (run_row["indexed_count"], run_row["skipped_count"], run_row["failed_count"]), (3, 1, 0)
        )

    def test_image_query_pushes_set_filter_into_chroma_and_prefers_scope(self):
        fake_client = FakeImageClient()
        fake_provider = FakeImageProvider()
        with patch("mtg_card_intel.embeddings.get_chroma_client", return_value=fake_client):
            build_image_index(
                image_version="art_crop",
                rebuild=True,
                verbose=False,
                settings=self.settings,
                provider=fake_provider,
            )
            matches = find_cards_by_image_query(
                "blade",
                top_k=5,
                set_codes=["m13"],
                min_score=0.2,
                settings=self.settings,
                provider=fake_provider,
            )

        self.assertEqual(
            fake_client.collection.last_where,
            {"$and": [{"image_version": "art_crop"}, {"set_code": "m13"}]},
        )
        self.assertEqual([match.card.scryfall_id for match in matches], ["murder-old"])

    def test_image_query_applies_color_and_mana_value_filters(self):
        fake_client = FakeImageClient()
        fake_provider = FakeImageProvider()
        with patch("mtg_card_intel.embeddings.get_chroma_client", return_value=fake_client):
            build_image_index(
                image_version="art_crop",
                rebuild=True,
                verbose=False,
                settings=self.settings,
                provider=fake_provider,
            )
            matches = find_cards_by_image_query(
                "card with a cat in the art",
                top_k=5,
                colors=["W"],
                mana_value_max=1,
                min_score=0.2,
                settings=self.settings,
                provider=fake_provider,
            )

        self.assertEqual([match.card.scryfall_id for match in matches], ["healer"])

    def test_find_cards_by_similar_image_applies_color_filters(self):
        fake_client = FakeImageClient()
        fake_provider = FakeImageProvider()
        query_image = self.settings.images_dir / "cat_reference_art_crop.jpg"
        query_image.write_bytes(b"fake-image-bytes")
        with patch("mtg_card_intel.embeddings.get_chroma_client", return_value=fake_client):
            build_image_index(
                image_version="art_crop",
                rebuild=True,
                verbose=False,
                settings=self.settings,
                provider=fake_provider,
            )
            matches = find_cards_by_similar_image(
                query_image,
                top_k=5,
                colors=["W"],
                min_score=0.2,
                settings=self.settings,
                provider=fake_provider,
            )

        self.assertEqual([match.card.scryfall_id for match in matches], ["healer"])

    def test_find_cards_by_similar_image_returns_deduped_cards(self):
        fake_client = FakeImageClient()
        fake_provider = FakeImageProvider()
        query_image = self.settings.images_dir / "cat_reference_art_crop.jpg"
        query_image.write_bytes(b"fake-image-bytes")
        with patch("mtg_card_intel.embeddings.get_chroma_client", return_value=fake_client):
            build_image_index(
                image_version="art_crop",
                rebuild=True,
                verbose=False,
                settings=self.settings,
                provider=fake_provider,
            )
            matches = find_cards_by_similar_image(
                query_image,
                top_k=5,
                min_score=0.2,
                settings=self.settings,
                provider=fake_provider,
            )

        self.assertEqual(matches[0].card.scryfall_id, "healer")
        self.assertEqual(matches[0].mode, "image_similarity")
        self.assertIn("Image similarity match", matches[0].explanation)

    def test_find_similar_card_art_excludes_same_oracle_by_default(self):
        fake_client = FakeImageClient()
        fake_provider = FakeImageProvider()
        with patch("mtg_card_intel.embeddings.get_chroma_client", return_value=fake_client):
            build_image_index(
                image_version="art_crop",
                rebuild=True,
                verbose=False,
                settings=self.settings,
                provider=fake_provider,
            )
            matches = find_similar_card_art(
                "healer",
                top_k=5,
                min_score=0.0,
                settings=self.settings,
                provider=fake_provider,
            )

        self.assertEqual([match.card.scryfall_id for match in matches], ["murder-old"])
        self.assertIn("reference image", matches[0].explanation)

    def test_find_similar_card_art_respects_set_scope(self):
        fake_client = FakeImageClient()
        fake_provider = FakeImageProvider()
        with patch("mtg_card_intel.embeddings.get_chroma_client", return_value=fake_client):
            build_image_index(
                image_version="art_crop",
                rebuild=True,
                verbose=False,
                settings=self.settings,
                provider=fake_provider,
            )
            matches = find_similar_card_art(
                "murder-old",
                top_k=5,
                set_codes=["m13"],
                min_score=0.2,
                settings=self.settings,
                provider=fake_provider,
                exclude_self=False,
            )

        self.assertEqual([match.card.scryfall_id for match in matches], ["murder-old"])

    def test_find_similar_card_art_applies_mana_value_filters(self):
        fake_client = FakeImageClient()
        fake_provider = FakeImageProvider()
        with patch("mtg_card_intel.embeddings.get_chroma_client", return_value=fake_client):
            build_image_index(
                image_version="art_crop",
                rebuild=True,
                verbose=False,
                settings=self.settings,
                provider=fake_provider,
            )
            matches = find_similar_card_art(
                "murder-old",
                top_k=5,
                mana_value_max=1,
                min_score=0.0,
                settings=self.settings,
                provider=fake_provider,
                exclude_self=False,
            )

        self.assertEqual([match.card.scryfall_id for match in matches], ["healer"])

    def test_find_similar_card_art_accepts_cleaned_cached_image_path(self):
        fake_client = FakeImageClient()
        fake_provider = FakeImageProvider()
        with connect(self.settings.database_path) as conn:
            conn.execute(
                "UPDATE images SET local_path = ? WHERE image_id = ?",
                (
                    str(self.settings.images_dir / "healer_cat_art_crop.jpg?1783948679"),
                    "healer-art",
                ),
            )
        with patch("mtg_card_intel.embeddings.get_chroma_client", return_value=fake_client):
            build_image_index(
                image_version="art_crop",
                rebuild=True,
                verbose=False,
                settings=self.settings,
                provider=fake_provider,
            )
            matches = find_similar_card_art(
                "healer",
                top_k=5,
                min_score=0.0,
                settings=self.settings,
                provider=fake_provider,
            )

        self.assertEqual([match.card.scryfall_id for match in matches], ["murder-old"])

    def test_find_cards_by_similar_image_raises_for_missing_file(self):
        with self.assertRaises(FileNotFoundError):
            find_cards_by_similar_image(
                self.settings.images_dir / "missing_query_art.jpg",
                settings=self.settings,
                provider=FakeImageProvider(),
            )

    def test_find_cards_by_similar_image_reports_unsupported_format(self):
        query_path = self.settings.images_dir / "query.heic"
        query_path.parent.mkdir(parents=True, exist_ok=True)
        query_path.write_bytes(b"fake-heic")

        class BrokenImageProvider(FakeImageProvider):
            def embed_images(self, paths):
                raise OSError("cannot identify image file")

        with self.assertRaisesRegex(ValueError, "Please convert it to JPEG or PNG"):
            find_cards_by_similar_image(
                query_path,
                settings=self.settings,
                provider=BrokenImageProvider(),
            )

    def test_build_image_index_records_unreadable_cached_file_message(self):
        fake_client = FakeImageClient()

        class BrokenImageProvider(FakeImageProvider):
            def embed_images(self, paths):
                if "healer_cat_art_crop" in str(paths[0]):
                    raise OSError("cannot identify image file")
                return super().embed_images(paths)

        with patch("mtg_card_intel.embeddings.get_chroma_client", return_value=fake_client):
            build_image_index(
                image_version="art_crop",
                rebuild=True,
                verbose=False,
                settings=self.settings,
                provider=BrokenImageProvider(),
            )

        with connect(self.settings.database_path) as conn:
            run_row = conn.execute(
                "SELECT indexed_count, failed_count, message FROM image_index_runs ORDER BY id DESC LIMIT 1"
            ).fetchone()

        self.assertEqual(run_row["failed_count"], 1)
        self.assertEqual(run_row["indexed_count"], 2)
        self.assertIn("1 cached file unreadable during embedding", run_row["message"])

    def test_ensure_image_index_skips_when_index_is_fresh(self):
        fake_client = FakeImageClient()
        fake_provider = FakeImageProvider()
        with patch("mtg_card_intel.embeddings.get_chroma_client", return_value=fake_client):
            build_image_index(
                image_version="art_crop",
                rebuild=True,
                verbose=False,
                settings=self.settings,
                provider=fake_provider,
            )
            report = ensure_image_index(
                image_version="art_crop",
                verbose=False,
                settings=self.settings,
                provider=fake_provider,
            )

        self.assertFalse(report.rebuilt)
        self.assertEqual(report.indexed_count, 3)

    def test_ensure_image_index_skips_when_broader_scope_already_covers_subset(self):
        fake_client = FakeImageClient()
        fake_provider = FakeImageProvider()
        with patch("mtg_card_intel.embeddings.get_chroma_client", return_value=fake_client):
            build_image_index(
                image_version="art_crop",
                set_codes=["10e", "m13"],
                rebuild=True,
                verbose=False,
                settings=self.settings,
                provider=fake_provider,
            )
            report = ensure_image_index(
                image_version="art_crop",
                set_codes=["10e"],
                verbose=False,
                settings=self.settings,
                provider=fake_provider,
            )

        self.assertFalse(report.rebuilt)
        self.assertEqual(report.indexed_count, 2)

    def test_build_image_index_rebuild_only_clears_current_scope(self):
        fake_client = FakeImageClient()
        fake_provider = FakeImageProvider()
        with patch("mtg_card_intel.embeddings.get_chroma_client", return_value=fake_client):
            build_image_index(
                image_version="art_crop",
                set_codes=["m13"],
                rebuild=True,
                verbose=False,
                settings=self.settings,
                provider=fake_provider,
            )
            build_image_index(
                image_version="art_crop",
                set_codes=["10e"],
                rebuild=True,
                verbose=False,
                settings=self.settings,
                provider=fake_provider,
            )

        self.assertIn("murder-old-art", fake_client.collection.embeddings)
        self.assertIn("healer-art", fake_client.collection.embeddings)
        self.assertNotIn("murder-new-art", fake_client.collection.embeddings)

    def test_build_embedding_text_adds_structured_annotations(self):
        text = build_embedding_text(
            {
                "name": "Murder",
                "type_line": "Instant",
                "oracle_text": "Destroy target creature.",
                "keywords": [],
                "colors": ["B"],
                "color_identity": ["B"],
                "mana_cost": "{1}{B}{B}",
                "cmc": 3,
            }
        )

        self.assertIn("name: Murder", text)
        self.assertIn("type: Instant", text)
        self.assertIn("oracle: Destroy target creature.", text)
        self.assertIn("mechanics: removal", text)
        self.assertIn("targets: creature", text)
        self.assertIn("mana value: 3", text)

    def test_text_index_stores_structured_embedding_documents(self):
        fake_client = FakeClient()
        with patch("mtg_card_intel.embeddings.get_chroma_client", return_value=fake_client):
            from mtg_card_intel.retrieval import build_text_index

            provider = FakeProvider()
            build_text_index(provider=provider, rebuild=True, settings=self.settings)

        murder_doc = fake_client.collection.docs["murder-old"]
        healer_doc = fake_client.collection.docs["healer"]
        self.assertIn("mechanics: removal", murder_doc)
        self.assertIn("targets: creature", murder_doc)
        self.assertIn("mechanics: lifegain", healer_doc)

    def test_literal_oracle_text_query_uses_lexical_path(self):
        matches = find_cards(oracle="destroy target creature", top_k=5, settings=self.settings)
        self.assertEqual(len(matches), 1)
        self.assertEqual(matches[0].mode, "oracle")
        self.assertEqual(matches[0].card.name, "Murder")
        self.assertEqual(matches[0].card.released_at, "2012-07-13")

    def test_literal_oracle_text_query_does_not_match_type_line_leakage(self):
        matches = find_cards(oracle="destroy target creature", top_k=10, settings=self.settings)
        names = [match.card.name for match in matches]

        self.assertNotIn("King Suleiman Test", names)

    def test_structured_find_cards_api(self):
        fake_client = FakeClient()
        with patch("mtg_card_intel.embeddings.get_chroma_client", return_value=fake_client):
            from mtg_card_intel.retrieval import build_text_index

            provider = FakeProvider()
            build_text_index(provider=provider, rebuild=True, settings=self.settings)
            oracle_matches = find_cards(
                oracle="destroy target creature", top_k=5, settings=self.settings
            )
            semantic_matches = find_cards(
                semantic="kill any monster",
                colors=["B"],
                mv=3,
                top_k=5,
                min_score=0.2,
                provider=provider,
                settings=self.settings,
            )
        filtered_matches = find_cards(
            colors=["B"],
            mv=3,
            top_k=5,
            settings=self.settings,
        )
        set_filtered_matches = find_cards(
            name="Murder",
            set_codes=["fdn"],
            top_k=5,
            settings=self.settings,
        )
        self.assertEqual(oracle_matches[0].card.name, "Murder")
        self.assertEqual(oracle_matches[0].mode, "oracle")
        self.assertEqual(semantic_matches[0].card.name, "Murder")
        self.assertEqual(filtered_matches[0].card.name, "Murder")
        self.assertEqual(set_filtered_matches[0].card.set_code, "fdn")
        self.assertEqual(len(set_filtered_matches), 1)

    def test_build_text_index_logs_progress_and_batches(self):
        fake_client = FakeClient()
        provider = FakeProvider()
        output = StringIO()
        with (
            patch("mtg_card_intel.embeddings.get_chroma_client", return_value=fake_client),
            redirect_stdout(output),
        ):
            from mtg_card_intel.retrieval import build_text_index

            report = build_text_index(
                provider=provider,
                rebuild=True,
                batch_size=2,
                verbose=True,
                settings=self.settings,
            )

        self.assertEqual(report.indexed_count, 4)
        self.assertEqual(len(provider.calls), 2)
        self.assertEqual(len(provider.calls[0]), 2)
        self.assertEqual(len(provider.calls[1]), 2)
        text = output.getvalue()
        self.assertIn("Building text index for 4 cards", text)
        self.assertIn("Processing batch 1", text)
        self.assertIn("Indexed 4/4 cards", text)
        self.assertIn("Text index completed", text)

    def test_ensure_text_index_skips_when_state_is_fresh(self):
        fake_client = FakeClient()
        provider = FakeProvider()
        with patch("mtg_card_intel.embeddings.get_chroma_client", return_value=fake_client):
            from mtg_card_intel.retrieval import build_text_index

            initial = build_text_index(
                provider=provider,
                rebuild=True,
                batch_size=2,
                verbose=False,
                settings=self.settings,
            )
            report = ensure_text_index(
                provider=provider,
                batch_size=2,
                verbose=False,
                settings=self.settings,
            )

        self.assertTrue(initial.rebuilt)
        self.assertFalse(report.rebuilt)
        self.assertEqual(report.indexed_count, 4)

    def test_ensure_text_index_rebuilds_when_state_is_stale(self):
        fake_client = FakeClient()
        provider = FakeProvider()
        with patch("mtg_card_intel.embeddings.get_chroma_client", return_value=fake_client):
            from mtg_card_intel.retrieval import build_text_index

            build_text_index(
                provider=provider,
                rebuild=True,
                batch_size=2,
                verbose=False,
                settings=self.settings,
            )

            latest_sync = self.store.get_latest_completed_sync(self.settings.default_bulk_type)
            mark_text_index_stale(
                bulk_type=self.settings.default_bulk_type,
                source_run_id=int(latest_sync["id"]) if latest_sync else None,
                bulk_updated_at=latest_sync["updated_at"] if latest_sync else None,
                reason="test stale state",
                settings=self.settings,
            )

            calls_before = len(provider.calls)
            report = ensure_text_index(
                provider=provider,
                batch_size=2,
                verbose=False,
                settings=self.settings,
            )

        self.assertTrue(report.rebuilt)
        self.assertGreater(len(provider.calls), calls_before)

    def test_rejects_ambiguous_or_empty_structured_inputs(self):
        with self.assertRaises(ValueError):
            find_cards(
                oracle="destroy target creature",
                semantic="destroy target creature",
                settings=self.settings,
            )
        with self.assertRaises(ValueError):
            find_cards(settings=self.settings)

    def test_art_tag_lookup(self):
        matches = find_cards_by_art_tag("cat", settings=self.settings)
        self.assertEqual(len(matches), 1)
        self.assertEqual(matches[0].card.name, "Soul Warden")


if __name__ == "__main__":
    unittest.main()
