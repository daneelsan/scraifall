"""Embedding providers and ChromaDB helpers for text and image search."""

from __future__ import annotations

from abc import ABC, abstractmethod
from time import perf_counter
from typing import Any

from pathlib import Path

from .config import DEFAULT_LOCAL_IMAGE_EMBEDDING_MODEL, Settings, get_settings
from .index_state import mark_text_index_fresh, utcnow_iso
from .normalize import build_embedding_text
from .types import IndexReport

DEFAULT_LOCAL_EMBEDDING_MODEL = "paraphrase-multilingual-MiniLM-L12-v2"
_LOCAL_PROVIDER_CACHE: dict[str, "LocalEmbeddingProvider"] = {}
_LOCAL_MODEL_CACHE: dict[str, Any] = {}
_LOCAL_MODEL_LOADED_AT: dict[str, str] = {}
_LOCAL_IMAGE_PROVIDER_CACHE: dict[str, "LocalImageEmbeddingProvider"] = {}
_LOCAL_IMAGE_MODEL_CACHE: dict[str, Any] = {}
_LOCAL_IMAGE_PROCESSOR_CACHE: dict[str, Any] = {}
_LOCAL_IMAGE_MODEL_LOADED_AT: dict[str, str] = {}


class EmbeddingProvider(ABC):
    """Abstract interface for embedding documents and query text."""

    name = "base"

    @abstractmethod
    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        """Return one embedding vector for each input document."""

        raise NotImplementedError

    @abstractmethod
    def embed_query(self, text: str) -> list[float]:
        """Return an embedding vector for a single query string."""

        raise NotImplementedError


class LocalEmbeddingProvider(EmbeddingProvider):
    """Sentence-transformers provider used for local semantic search."""

    name = "local"

    def __init__(self, model_name: str = DEFAULT_LOCAL_EMBEDDING_MODEL):
        self.model_name = model_name
        self._model = None

    @property
    def model(self):
        """Lazily load and cache the sentence-transformers model."""

        if self._model is None:
            cached_model = _LOCAL_MODEL_CACHE.get(self.model_name)
            if cached_model is not None:
                self._model = cached_model
                return self._model
            try:
                from sentence_transformers import SentenceTransformer
            except ImportError as exc:
                raise RuntimeError(
                    "sentence-transformers is required for LocalEmbeddingProvider"
                ) from exc
            self._model = SentenceTransformer(self.model_name)
            _LOCAL_MODEL_CACHE[self.model_name] = self._model
            _LOCAL_MODEL_LOADED_AT.setdefault(self.model_name, utcnow_iso())
        return self._model

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        """Embed a batch of documents with normalized local vectors."""

        vectors = self.model.encode(texts, convert_to_numpy=False, normalize_embeddings=True)
        return [list(map(float, vector)) for vector in vectors]

    def embed_query(self, text: str) -> list[float]:
        """Embed a single query using the local document encoder."""

        return self.embed_documents([text])[0]


class RemoteEmbeddingProvider(EmbeddingProvider):
    """Placeholder adapter for future hosted embedding providers."""

    name = "remote"

    def __init__(self, client: Any | None = None):
        self.client = client

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        """Raise until a concrete remote provider implementation is added."""

        raise NotImplementedError(
            "RemoteEmbeddingProvider is an adapter point for future hosted embeddings"
        )

    def embed_query(self, text: str) -> list[float]:
        """Raise until a concrete remote provider implementation is added."""

        raise NotImplementedError(
            "RemoteEmbeddingProvider is an adapter point for future hosted embeddings"
        )


class ImageEmbeddingProvider(ABC):
    """Abstract interface for embedding cached images and text queries."""

    name = "image-base"

    @abstractmethod
    def embed_images(self, paths: list[str]) -> list[list[float]]:
        """Return one embedding vector for each local image path."""

        raise NotImplementedError

    @abstractmethod
    def embed_query(self, text: str) -> list[float]:
        """Return an embedding vector for one text query."""

        raise NotImplementedError

    def embed_image(self, path: str) -> list[float]:
        """Return an embedding vector for one local image path."""

        return self.embed_images([path])[0]


class LocalImageEmbeddingProvider(ImageEmbeddingProvider):
    """Local CLIP-style provider used for text-to-image concept retrieval."""

    name = "local_image"

    def __init__(self, model_name: str = DEFAULT_LOCAL_IMAGE_EMBEDDING_MODEL):
        self.model_name = model_name
        self._model = None
        self._processor = None

    @property
    def model(self):
        """Lazily load and cache the local CLIP model."""

        if self._model is None:
            cached_model = _LOCAL_IMAGE_MODEL_CACHE.get(self.model_name)
            if cached_model is not None:
                self._model = cached_model
                return self._model
            try:
                from transformers import CLIPModel
            except ImportError as exc:
                raise RuntimeError(
                    "transformers is required for LocalImageEmbeddingProvider"
                ) from exc
            self._model = CLIPModel.from_pretrained(self.model_name)
            self._model.eval()
            _LOCAL_IMAGE_MODEL_CACHE[self.model_name] = self._model
            _LOCAL_IMAGE_MODEL_LOADED_AT.setdefault(self.model_name, utcnow_iso())
        return self._model

    @property
    def processor(self):
        """Lazily load and cache the CLIP processor."""

        if self._processor is None:
            cached_processor = _LOCAL_IMAGE_PROCESSOR_CACHE.get(self.model_name)
            if cached_processor is not None:
                self._processor = cached_processor
                return self._processor
            try:
                from transformers import AutoProcessor
            except ImportError as exc:
                raise RuntimeError(
                    "transformers is required for LocalImageEmbeddingProvider"
                ) from exc
            self._processor = AutoProcessor.from_pretrained(self.model_name)
            _LOCAL_IMAGE_PROCESSOR_CACHE[self.model_name] = self._processor
        return self._processor

    @staticmethod
    def _normalize(vectors):
        import torch

        return torch.nn.functional.normalize(vectors, p=2, dim=-1)

    @staticmethod
    def _feature_tensor(model_output):
        """Extract the projected feature tensor across transformers versions.

        In newer ``transformers`` releases, CLIP ``get_image_features`` and
        ``get_text_features`` return a ``BaseModelOutputWithPooling`` whose
        ``pooler_output`` holds the projected embedding. Older releases return
        the tensor directly.
        """

        if hasattr(model_output, "pooler_output"):
            return model_output.pooler_output
        return model_output

    def embed_images(self, paths: list[str]) -> list[list[float]]:
        """Embed a batch of cached local images using CLIP image features."""

        try:
            from PIL import Image
        except ImportError as exc:
            raise RuntimeError(
                "Pillow is required for LocalImageEmbeddingProvider image loading"
            ) from exc
        import torch

        images = []
        for path in paths:
            with Image.open(path) as image:
                images.append(image.convert("RGB"))
        inputs = self.processor(images=images, return_tensors="pt")
        with torch.no_grad():
            model_output = self.model.get_image_features(**inputs)
        vectors = self._feature_tensor(model_output)
        normalized = self._normalize(vectors)
        return [list(map(float, row)) for row in normalized.cpu().tolist()]

    def embed_query(self, text: str) -> list[float]:
        """Embed one text query into the shared CLIP embedding space."""

        import torch

        inputs = self.processor(text=[text], return_tensors="pt", padding=True, truncation=True)
        with torch.no_grad():
            model_output = self.model.get_text_features(**inputs)
        vectors = self._feature_tensor(model_output)
        normalized = self._normalize(vectors)
        return list(map(float, normalized[0].cpu().tolist()))


def resolve_provider(
    provider: str | EmbeddingProvider | None = None,
) -> EmbeddingProvider:
    """Resolve a provider name or object into an embedding provider instance."""

    if provider is None or provider == "local":
        if "local" not in _LOCAL_PROVIDER_CACHE:
            _LOCAL_PROVIDER_CACHE["local"] = LocalEmbeddingProvider()
        return _LOCAL_PROVIDER_CACHE["local"]
    if provider == "remote":
        return RemoteEmbeddingProvider()
    if isinstance(provider, EmbeddingProvider):
        return provider
    raise ValueError(f"Unsupported provider: {provider}")


def resolve_image_provider(
    provider: str | ImageEmbeddingProvider | None = None,
    settings: Settings | None = None,
) -> ImageEmbeddingProvider:
    """Resolve an image provider name or object into an embedding provider instance."""

    settings = settings or get_settings()
    if provider is None or provider == "local":
        model_name = settings.local_image_embedding_model
        if model_name not in _LOCAL_IMAGE_PROVIDER_CACHE:
            _LOCAL_IMAGE_PROVIDER_CACHE[model_name] = LocalImageEmbeddingProvider(model_name)
        return _LOCAL_IMAGE_PROVIDER_CACHE[model_name]
    if isinstance(provider, ImageEmbeddingProvider):
        return provider
    if (
        provider is not None
        and hasattr(provider, "embed_images")
        and hasattr(provider, "embed_query")
    ):
        return provider
    raise ValueError(f"Unsupported image provider: {provider}")


def get_chroma_client(settings: Settings | None = None):
    """Return the persistent Chroma client configured for this project."""

    settings = settings or get_settings()
    try:
        import chromadb
    except ImportError as exc:
        raise RuntimeError("chromadb is required for semantic indexing") from exc
    return chromadb.PersistentClient(path=str(settings.chroma_dir))


def get_text_collection(
    provider: str | EmbeddingProvider | None = None, settings: Settings | None = None
):
    """Return the persistent Chroma collection used for text-card embeddings."""

    settings = settings or get_settings()
    embedding_provider = resolve_provider(provider)
    client = get_chroma_client(settings)
    try:
        from chromadb.utils.embedding_functions import (
            SentenceTransformerEmbeddingFunction,
        )
    except ImportError:
        SentenceTransformerEmbeddingFunction = None

    embedding_function = None
    if SentenceTransformerEmbeddingFunction is not None and isinstance(
        embedding_provider, LocalEmbeddingProvider
    ):
        embedding_function = SentenceTransformerEmbeddingFunction(
            model_name=embedding_provider.model_name
        )

    kwargs: dict[str, Any] = {"metadata": {"hnsw:space": "cosine"}}
    if embedding_function is not None:
        kwargs["embedding_function"] = embedding_function
    return client.get_or_create_collection(settings.text_collection_name, **kwargs)


def get_art_collection(settings: Settings | None = None):
    """Return the persistent Chroma collection used for cached art-image embeddings."""

    settings = settings or get_settings()
    client = get_chroma_client(settings)
    return client.get_or_create_collection(
        settings.art_collection_name,
        metadata={"hnsw:space": "cosine"},
    )


def resolve_cached_image_path(local_path: str | Path | None) -> str | None:
    """Return the usable on-disk path for a cached image row.

    Older cache rows may still point at filenames that accidentally kept a URL
    query suffix such as ``?1783948679``. The web layer already normalizes those
    files on disk, so image-indexing and image-to-image retrieval need to accept
    either the legacy stored path or the cleaned filename.
    """

    if not local_path:
        return None
    original_path = Path(local_path)
    cleaned_path = Path(str(local_path).split("?", 1)[0])
    if original_path.exists():
        return str(original_path)
    if cleaned_path.exists():
        return str(cleaned_path)
    return str(cleaned_path if "?" in original_path.name else original_path)


def _log(verbose: bool, message: str) -> None:
    if verbose:
        print(f"[mtg-card-intel] {message}")


def _image_collection_where(
    image_version: str,
    set_codes: list[str] | None = None,
) -> dict[str, Any]:
    """Build a Chroma metadata filter for one image-index scope."""

    clauses: list[dict[str, Any]] = [{"image_version": image_version}]
    if set_codes:
        if len(set_codes) == 1:
            clauses.append({"set_code": set_codes[0]})
        else:
            clauses.append({"$or": [{"set_code": code} for code in set_codes]})
    if len(clauses) == 1:
        return clauses[0]
    return {"$and": clauses}


def build_text_index(
    store,
    provider: str | EmbeddingProvider | None = None,
    rebuild: bool = False,
    batch_size: int = 256,
    verbose: bool = True,
    settings: Settings | None = None,
) -> IndexReport:
    """Build or refresh the persistent semantic text index in ChromaDB.

    Args:
        store: Storage backend used to fetch normalized card records.
        provider: Embedding provider name or instance.
        rebuild: Whether to clear the collection before indexing.
        batch_size: Number of cards to index per batch.
        verbose: Whether to print progress messages.
        settings: Optional runtime settings override.

    Returns:
        An ``IndexReport`` describing the completed indexing run.
    """

    settings = settings or get_settings()
    if batch_size <= 0:
        raise ValueError("batch_size must be greater than zero")

    started_at = perf_counter()
    records = store.fetch_cards_for_embedding()
    embedding_provider = resolve_provider(provider)
    _log(
        verbose,
        f"Building text index for {len(records)} cards with provider={embedding_provider.name!r}, batch_size={batch_size}...",
    )
    _log(verbose, "Opening Chroma collection...")
    collection = get_text_collection(provider=provider, settings=settings)

    if rebuild:
        _log(verbose, "Rebuilding collection from scratch...")
        try:
            collection.delete(where={})
        except Exception:
            pass

    ids = [record["scryfall_id"] for record in records]
    _log(verbose, "Preparing embedding documents...")
    documents = [build_embedding_text(record) for record in records]
    metadatas = [
        {
            "name": record["name"],
            "set_code": record.get("set_code") or "",
            "rarity": record.get("rarity") or "",
            "has_image": bool(record.get("has_image")),
            "colors": ",".join(record.get("colors") or []),
        }
        for record in records
    ]

    uses_collection_embedding = (
        hasattr(collection, "_embedding_function")
        and getattr(collection, "_embedding_function", None) is not None
    )

    if uses_collection_embedding:
        _log(
            verbose,
            "Collection embedding function detected; indexing in document batches...",
        )
    else:
        _log(verbose, "Generating embeddings in batches...")

    indexed_count = 0
    for batch_index, start in enumerate(range(0, len(ids), batch_size), start=1):
        batch_ids = ids[start : start + batch_size]
        batch_documents = documents[start : start + batch_size]
        batch_metadatas = metadatas[start : start + batch_size]
        _log(
            verbose,
            f"Processing batch {batch_index}: cards {start + 1}-{start + len(batch_ids)} of {len(ids)}",
        )

        batch_embeddings = None
        if not uses_collection_embedding:
            batch_embeddings = embedding_provider.embed_documents(batch_documents)

        collection.upsert(
            ids=batch_ids,
            documents=batch_documents,
            metadatas=batch_metadatas,
            embeddings=batch_embeddings,
        )
        indexed_count += len(batch_ids)
        elapsed = perf_counter() - started_at
        rate = indexed_count / elapsed if elapsed > 0 else 0.0
        _log(
            verbose,
            f"Indexed {indexed_count}/{len(ids)} cards in {elapsed:.1f}s ({rate:.1f} cards/s)",
        )

    latest_sync = store.get_latest_completed_sync(settings.default_bulk_type)
    mark_text_index_fresh(
        provider=embedding_provider.name,
        indexed_count=indexed_count,
        source_run_id=int(latest_sync["id"]) if latest_sync else None,
        bulk_type=settings.default_bulk_type,
        bulk_updated_at=latest_sync["updated_at"] if latest_sync else None,
        settings=settings,
    )
    total_elapsed = perf_counter() - started_at
    _log(
        verbose,
        f"Text index completed: indexed {indexed_count} cards in {total_elapsed:.1f}s",
    )
    return IndexReport(
        provider=embedding_provider.name,
        collection_name=settings.text_collection_name,
        indexed_count=indexed_count,
        rebuilt=rebuild,
    )


def build_image_index(
    store,
    *,
    image_version: str = "art_crop",
    set_codes: list[str] | None = None,
    rebuild: bool = False,
    verbose: bool = True,
    settings: Settings | None = None,
    provider: str | ImageEmbeddingProvider | None = None,
) -> IndexReport:
    """Build or refresh the persistent image embedding index in Chroma."""

    settings = settings or get_settings()
    started_at = perf_counter()
    image_provider = resolve_image_provider(provider=provider, settings=settings)
    candidates = store.fetch_images_for_embedding(image_version=image_version, set_codes=set_codes)
    _log(
        verbose,
        f"Building image index for {len(candidates)} {image_version!r} image rows with provider={image_provider.name!r}...",
    )
    _log(verbose, "Opening art-image Chroma collection...")
    collection = get_art_collection(settings=settings)

    if rebuild:
        _log(verbose, "Rebuilding art-image collection from scratch...")
        try:
            collection.delete(where=_image_collection_where(image_version, set_codes))
        except Exception:
            pass

    run_id = store.start_image_index_run(
        model_name=getattr(image_provider, "model_name", image_provider.name),
        image_version=image_version,
        set_scope=set_codes,
        started_at=utcnow_iso(),
    )

    indexed_count = 0
    skipped_count = 0
    failed_count = 0
    unreadable_count = 0

    eligible = [
        record
        for record in candidates
        if record.get("status") == "downloaded" and record.get("local_path")
    ]
    skipped_count += len(candidates) - len(eligible)
    _log(
        verbose,
        f"Eligible cached images: {len(eligible)}; skipped non-cached rows: {skipped_count}",
    )

    try:
        for index, record in enumerate(eligible, start=1):
            local_path = resolve_cached_image_path(record["local_path"])
            if not local_path:
                failed_count += 1
                _log(verbose, "Failed to embed image row with empty local_path")
                continue
            try:
                embeddings = image_provider.embed_images([local_path])
            except Exception as exc:
                failed_count += 1
                if "cannot identify image file" in str(exc).lower():
                    unreadable_count += 1
                _log(verbose, f"Failed to embed {local_path}: {exc}")
                continue

            metadata = {
                "card_id": record["card_id"],
                "set_code": record.get("set_code") or "",
                "image_version": record["image_version"],
                "has_image": bool(record.get("has_image")),
                "face_index": (
                    int(record["face_index"]) if record.get("face_index") is not None else -1
                ),
                "name": record.get("name") or "",
                "local_path": local_path,
            }
            collection.upsert(
                ids=[record["image_id"]],
                embeddings=embeddings,
                metadatas=[metadata],
                documents=[local_path],
            )
            indexed_count += 1
            if verbose and (index == len(eligible) or index % 50 == 0):
                elapsed = perf_counter() - started_at
                rate = indexed_count / elapsed if elapsed > 0 else 0.0
                _log(
                    verbose,
                    f"Indexed {indexed_count}/{len(eligible)} images in {elapsed:.1f}s ({rate:.1f} images/s)",
                )

        status = "completed"
        message = None
        if unreadable_count > 0 and unreadable_count == failed_count:
            plural = "s" if unreadable_count != 1 else ""
            verb = "are" if unreadable_count != 1 else "is"
            message = (
                f"{unreadable_count} cached file{plural} unreadable during embedding; "
                f"{verb} present on disk but could not be indexed."
            )
        elif failed_count > 0:
            plural = "s" if failed_count != 1 else ""
            message = f"{failed_count} cached file{plural} failed during embedding."
    except Exception as exc:
        status = "failed"
        message = str(exc)
        raise
    finally:
        store.finish_image_index_run(
            run_id,
            indexed_count=indexed_count,
            skipped_count=skipped_count,
            failed_count=failed_count,
            status=status,
            ended_at=utcnow_iso(),
            message=message,
        )

    total_elapsed = perf_counter() - started_at
    _log(
        verbose,
        f"Image index completed: indexed {indexed_count} images in {total_elapsed:.1f}s",
    )
    return IndexReport(
        provider=image_provider.name,
        collection_name=settings.art_collection_name,
        indexed_count=indexed_count,
        rebuilt=rebuild,
    )


def image_query(
    query: str,
    *,
    top_k: int,
    where: dict[str, Any] | None = None,
    provider: str | ImageEmbeddingProvider | None = None,
    settings: Settings | None = None,
):
    """Run a text-to-image nearest-neighbor query against the art collection."""

    settings = settings or get_settings()
    collection = get_art_collection(settings=settings)
    image_provider = resolve_image_provider(provider=provider, settings=settings)
    query_embedding = image_provider.embed_query(query)
    return collection.query(
        query_embeddings=[query_embedding],
        n_results=top_k,
        where=where,
        include=["metadatas", "distances"],
    )


def image_query_by_embedding(
    query_embedding: list[float],
    *,
    top_k: int,
    where: dict[str, Any] | None = None,
    settings: Settings | None = None,
):
    """Run an image-nearest-neighbor query from a precomputed image embedding."""

    settings = settings or get_settings()
    collection = get_art_collection(settings=settings)
    return collection.query(
        query_embeddings=[query_embedding],
        n_results=top_k,
        where=where,
        include=["metadatas", "distances"],
    )


def semantic_query(
    query: str,
    *,
    top_k: int,
    where: dict[str, Any] | None = None,
    provider: str | EmbeddingProvider | None = None,
    settings: Settings | None = None,
):
    """Run a semantic nearest-neighbor query against the text collection."""

    settings = settings or get_settings()
    collection = get_text_collection(provider=provider, settings=settings)
    embedding_provider = resolve_provider(provider)
    query_embedding = embedding_provider.embed_query(query)
    return collection.query(query_embeddings=[query_embedding], n_results=top_k, where=where)


def get_embedding_runtime_status(
    provider: str | EmbeddingProvider | None = "local",
) -> dict[str, Any]:
    """Return lightweight runtime status for the configured embedding provider."""

    embedding_provider = resolve_provider(provider)
    if isinstance(embedding_provider, LocalEmbeddingProvider):
        loaded_at = _LOCAL_MODEL_LOADED_AT.get(embedding_provider.model_name)
        return {
            "provider": embedding_provider.name,
            "model_name": embedding_provider.model_name,
            "model_loaded": loaded_at is not None,
            "loaded_at": loaded_at,
        }
    return {
        "provider": embedding_provider.name,
        "model_name": None,
        "model_loaded": False,
        "loaded_at": None,
    }


def get_image_embedding_runtime_status(
    provider: str | ImageEmbeddingProvider | None = "local",
    settings: Settings | None = None,
) -> dict[str, Any]:
    """Return lightweight runtime status for the configured image provider."""

    image_provider = resolve_image_provider(provider=provider, settings=settings)
    if isinstance(image_provider, LocalImageEmbeddingProvider):
        loaded_at = _LOCAL_IMAGE_MODEL_LOADED_AT.get(image_provider.model_name)
        return {
            "provider": image_provider.name,
            "model_name": image_provider.model_name,
            "model_loaded": loaded_at is not None,
            "loaded_at": loaded_at,
        }
    return {
        "provider": image_provider.name,
        "model_name": getattr(image_provider, "model_name", None),
        "model_loaded": False,
        "loaded_at": None,
    }
