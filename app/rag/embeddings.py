from functools import lru_cache
from threading import Lock
from typing import Protocol

from app.core.config import settings
from app.observability.metrics import EMBEDDING_REQUESTS_TOTAL


class EmbeddingProvider(Protocol):
    @property
    def dimension(self) -> int: ...

    def embed_documents(self, texts: list[str]) -> list[list[float]]: ...

    def embed_query(self, text: str) -> list[float]: ...


class SentenceTransformerEmbeddingProvider:
    """Lazy local sentence-transformers adapter hidden behind a small interface."""

    def __init__(self, model_name: str, dimension: int) -> None:
        self._model_name = model_name
        self._dimension = dimension
        self._model = None
        self._load_lock = Lock()

    @property
    def dimension(self) -> int:
        return self._dimension

    def _get_model(self):
        if self._model is None:
            with self._load_lock:
                if self._model is None:
                    from sentence_transformers import SentenceTransformer

                    model = SentenceTransformer(self._model_name)
                    dimension_getter = getattr(model, "get_embedding_dimension", None)
                    actual_dimension = (
                        dimension_getter()
                        if dimension_getter is not None
                        else model.get_sentence_embedding_dimension()
                    )
                    if actual_dimension != self._dimension:
                        raise ValueError(
                            "EMBEDDING_DIMENSION does not match the configured embedding model"
                        )
                    self._model = model
        return self._model

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        EMBEDDING_REQUESTS_TOTAL.labels(operation="documents").inc()
        vectors = self._get_model().encode(
            texts,
            normalize_embeddings=True,
            convert_to_numpy=True,
            show_progress_bar=False,
        )
        return [vector.tolist() for vector in vectors]

    def embed_query(self, text: str) -> list[float]:
        EMBEDDING_REQUESTS_TOTAL.labels(operation="query").inc()
        vector = self._get_model().encode(
            text,
            normalize_embeddings=True,
            convert_to_numpy=True,
            show_progress_bar=False,
        )
        return vector.tolist()


@lru_cache(maxsize=1)
def build_embedding_provider() -> EmbeddingProvider:
    return SentenceTransformerEmbeddingProvider(
        model_name=settings.embedding_model,
        dimension=settings.embedding_dimension,
    )
