import logging
from time import perf_counter

from app.core.config import settings
from app.observability.logging import log_event
from app.observability.metrics import (
    RAG_RESULTS_RETURNED_TOTAL,
    RAG_SEARCH_DURATION_SECONDS,
    RAG_SEARCHES_TOTAL,
)
from app.rag.embeddings import EmbeddingProvider, build_embedding_provider
from app.rag.repository import KnowledgeRepository, PgVectorKnowledgeRepository
from app.rag.schemas import RunbookSearchResult


class RunbookRetriever:
    def __init__(
        self,
        embeddings: EmbeddingProvider,
        repository: KnowledgeRepository,
        *,
        top_k: int,
        max_content_chars: int,
    ) -> None:
        self._embeddings = embeddings
        self._repository = repository
        self._top_k = top_k
        self._max_content_chars = max_content_chars

    def search(self, query: str, limit: int | None = None) -> list[RunbookSearchResult]:
        query = query.strip()
        if len(query) < 3 or len(query) > 500:
            raise ValueError("query length must be between 3 and 500 characters")
        bounded_limit = min(limit or self._top_k, self._top_k, 10)
        if bounded_limit < 1:
            raise ValueError("limit must be at least 1")

        started_at = perf_counter()
        RAG_SEARCHES_TOTAL.inc()
        log_event(logging.INFO, "rag_search_started", query_length=len(query))
        try:
            query_embedding = self._embeddings.embed_query(query)
            results = self._repository.search(query_embedding, bounded_limit)
            bounded_results = [
                result.model_copy(update={"content": result.content[: self._max_content_chars]})
                for result in results
            ]
            RAG_RESULTS_RETURNED_TOTAL.inc(len(bounded_results))
            log_event(
                logging.INFO,
                "rag_search_completed",
                query_length=len(query),
                result_count=len(bounded_results),
                duration_ms=round((perf_counter() - started_at) * 1000, 3),
            )
            return bounded_results
        finally:
            RAG_SEARCH_DURATION_SECONDS.observe(perf_counter() - started_at)


def build_runbook_retriever() -> RunbookRetriever:
    return RunbookRetriever(
        build_embedding_provider(),
        PgVectorKnowledgeRepository(),
        top_k=settings.rag_top_k,
        max_content_chars=settings.rag_max_content_chars,
    )
