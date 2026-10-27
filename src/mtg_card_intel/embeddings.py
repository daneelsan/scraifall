"""Embedding providers and ChromaDB helpers for semantic card search."""

from __future__ import annotations

from abc import ABC, abstractmethod
from time import perf_counter
from typing import Any

from .config import Settings, get_settings
from .index_state import mark_text_index_fresh, utcnow_iso
from .normalize import build_embedding_text
from .types import IndexReport

DEFAULT_LOCAL_EMBEDDING_MODEL = "paraphrase-multilingual-MiniLM-L12-v2"
_LOCAL_PROVIDER_CACHE: dict[str, "LocalEmbeddingProvider"] = {}
_LOCAL_MODEL_CACHE: dict[str, Any] = {}
_LOCAL_MODEL_LOADED_AT: dict[str, str] = {}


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


def _log(verbose: bool, message: str) -> None:
    if verbose:
        print(f"[mtg-card-intel] {message}")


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
