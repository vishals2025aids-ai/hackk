import json
import math
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.ai.client import LLMResponse
from app.ai.investigator import Investigator
from app.ai.schemas import InvestigationRequest
from app.ai.tools.base import InvalidToolArgumentsError
from app.ai.tools.registry import build_tool_registry
from app.core.config import settings
from app.rag.ingest import (
    build_document_chunks,
    discover_markdown_files,
    ingest_knowledge,
)
from app.rag.retriever import RunbookRetriever
from app.rag.schemas import (
    EmbeddedKnowledgeChunk,
    IngestionResult,
    RunbookSearchResult,
    SearchRunbooksArguments,
)
from tests.test_ai import FakeLLMClient, final_response, tool_response


class KeywordEmbeddings:
    dimension = 3

    @staticmethod
    def _vector(text: str) -> list[float]:
        lowered = text.lower()
        scores = [
            sum(word in lowered for word in ("database", "postgres", "query", "orders")),
            sum(word in lowered for word in ("redis", "cache", "products", "connection")),
            sum(word in lowered for word in ("cpu", "processor", "compute", "saturation")),
        ]
        if not any(scores):
            return [0.1, 0.1, 0.1]
        length = math.sqrt(sum(score * score for score in scores))
        return [score / length for score in scores]

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [self._vector(text) for text in texts]

    def embed_query(self, text: str) -> list[float]:
        return self._vector(text)


class MemoryRepository:
    def __init__(self) -> None:
        self.records: dict[str, EmbeddedKnowledgeChunk] = {}
        self.last_query_vector: list[float] | None = None

    def sync_chunks(self, chunks: list[EmbeddedKnowledgeChunk]) -> IngestionResult:
        inserted = 0
        updated = 0
        for chunk in chunks:
            current = self.records.get(chunk.chunk_id)
            if current is None:
                inserted += 1
            elif current.content_hash != chunk.content_hash:
                updated += 1
            self.records[chunk.chunk_id] = chunk
        return IngestionResult(
            document_count=len({chunk.document_id for chunk in chunks}),
            chunk_count=len(chunks),
            inserted_count=inserted,
            updated_count=updated,
        )

    def search(self, embedding: list[float], limit: int) -> list[RunbookSearchResult]:
        self.last_query_vector = embedding
        ranked: list[tuple[float, EmbeddedKnowledgeChunk]] = []
        for record in self.records.values():
            similarity = sum(a * b for a, b in zip(embedding, record.embedding, strict=True))
            ranked.append((similarity, record))
        ranked.sort(key=lambda item: item[0], reverse=True)
        return [
            RunbookSearchResult(
                title=record.title,
                source=record.source,
                content=record.content,
                similarity=similarity,
            )
            for similarity, record in ranked[:limit]
        ]


def _write_knowledge(root: Path) -> None:
    (root / "runbooks").mkdir(parents=True)
    documents = {
        "slow_database.md": "# Slow Database Runbook\n\nPostgreSQL database query latency affects orders.",
        "redis_failure.md": "# Redis Failure Runbook\n\nRedis cache connection errors affect products.",
        "cpu_saturation.md": "# CPU Saturation Runbook\n\nCPU processor saturation affects compute latency.",
    }
    for name, content in documents.items():
        (root / "runbooks" / name).write_text(content, encoding="utf-8")


@pytest.fixture
def ingested_store(tmp_path: Path) -> tuple[RunbookRetriever, MemoryRepository]:
    root = tmp_path / "knowledge"
    _write_knowledge(root)
    embeddings = KeywordEmbeddings()
    repository = MemoryRepository()
    ingest_knowledge(root, embeddings, repository, chunk_size_chars=300)
    return (
        RunbookRetriever(
            embeddings,
            repository,
            top_k=5,
            max_content_chars=400,
        ),
        repository,
    )


def test_ingestion_discovers_chunks_and_preserves_metadata(tmp_path: Path) -> None:
    root = tmp_path / "knowledge"
    _write_knowledge(root)

    files = discover_markdown_files(root)
    chunks = build_document_chunks(files[0], root, max_chars=300)

    assert len(files) == 3
    assert chunks
    assert chunks[0].metadata == {
        "title": chunks[0].title,
        "source": chunks[0].source,
        "category": "runbooks",
        "chunk_index": 0,
    }


def test_repeated_ingestion_is_idempotent(tmp_path: Path) -> None:
    root = tmp_path / "knowledge"
    _write_knowledge(root)
    repository = MemoryRepository()
    embeddings = KeywordEmbeddings()

    first = ingest_knowledge(root, embeddings, repository, chunk_size_chars=300)
    second = ingest_knowledge(root, embeddings, repository, chunk_size_chars=300)

    assert first.inserted_count == first.chunk_count
    assert second.inserted_count == 0
    assert second.updated_count == 0
    assert len(repository.records) == first.chunk_count


@pytest.mark.parametrize(
    ("query", "expected_source"),
    [
        ("orders have high PostgreSQL database query latency", "slow_database.md"),
        ("products show Redis cache connection errors", "redis_failure.md"),
        ("processor CPU compute saturation is high", "cpu_saturation.md"),
    ],
)
def test_retrieval_finds_relevant_incident_runbook(
    ingested_store: tuple[RunbookRetriever, MemoryRepository],
    query: str,
    expected_source: str,
) -> None:
    retriever, _ = ingested_store

    results = retriever.search(query, limit=1)

    assert len(results) == 1
    assert results[0].source.endswith(expected_source)


def test_retrieval_respects_top_k(
    ingested_store: tuple[RunbookRetriever, MemoryRepository],
) -> None:
    retriever, _ = ingested_store
    assert len(retriever.search("database cache CPU investigation", limit=10)) == 3


def test_empty_query_is_rejected() -> None:
    with pytest.raises(ValidationError):
        SearchRunbooksArguments(query="   ", limit=1)


def test_rag_can_be_disabled(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "rag_enabled", False)

    registry = build_tool_registry()

    assert "search_runbooks" not in registry.names


def test_search_tool_has_no_sql_embedding_or_incident_state_boundary(
    ingested_store: tuple[RunbookRetriever, MemoryRepository],
) -> None:
    retriever, repository = ingested_store
    registry = build_tool_registry(rag_retriever=retriever)

    with pytest.raises(InvalidToolArgumentsError):
        registry.execute(
            "search_runbooks",
            {"query": "database latency", "limit": 1, "sql": "DROP TABLE products"},
        )
    result = registry.execute(
        "search_runbooks",
        {"query": "SELECT secrets FROM arbitrary_table", "limit": 1},
    )
    serialized = json.dumps(result)

    assert repository.last_query_vector is not None
    assert "embedding" not in serialized
    assert "incident_type" not in serialized
    assert "active" not in serialized
    assert set(result["results"][0]) == {"title", "source", "content", "similarity"}


def test_investigator_can_search_and_returns_only_executed_reference(
    ingested_store: tuple[RunbookRetriever, MemoryRepository],
) -> None:
    retriever, _ = ingested_store
    registry = build_tool_registry(rag_retriever=retriever)
    diagnosis = json.dumps(
        {
            "summary": "Telemetry is insufficient for a supported root cause.",
            "root_cause": "unknown",
            "confidence": 0.31,
            "affected_component": "unknown",
            "affected_component_type": "unknown",
            "failure_type": "unknown",
            "impacted_components": [],
            "evidence": [
                {
                    "source": "deployment",
                    "component_id": "unknown",
                    "finding": "No causal deployment evidence.",
                }
            ],
            "recommended_actions": ["Collect correlated runtime metrics."],
            "tools_used": [],
            "runbook_references": [
                {
                    "title": "Slow Database Runbook",
                    "source": "knowledge/runbooks/slow_database.md",
                },
                {"title": "Invented Guide", "source": "knowledge/secrets.md"},
            ],
        }
    )
    final = LLMResponse(
        content=diagnosis,
        tool_calls=(),
        assistant_message={"role": "assistant", "content": diagnosis},
        input_tokens=10,
        output_tokens=20,
    )
    fake_client = FakeLLMClient(
        [
            tool_response(
                "search_runbooks",
                '{"query":"high PostgreSQL database query latency","limit":1}',
            ),
            final_response(),
            tool_response("get_recent_metrics"),
            final,
        ]
    )

    response = Investigator(
        fake_client,
        tool_registry=registry,
        max_rounds=5,
    ).investigate(InvestigationRequest(incident="Investigate elevated order latency."))

    assert response.root_cause.value == "unknown"
    assert response.tools_used == ["search_runbooks", "get_recent_metrics"]
    assert [reference.model_dump() for reference in response.runbook_references] == [
        {
            "title": "Slow Database Runbook",
            "source": "knowledge/runbooks/slow_database.md",
        }
    ]
    assert "runbook alone is not runtime evidence" in fake_client.calls[2][0][-1]["content"].lower()
