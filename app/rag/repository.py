from datetime import datetime
from typing import Protocol

from pgvector.sqlalchemy import VECTOR
from sqlalchemy import JSON, DateTime, Integer, String, Text, delete, func, select
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from app.core.config import settings
from app.db.session import SessionLocal
from app.rag.schemas import EmbeddedKnowledgeChunk, IngestionResult, RunbookSearchResult


class KnowledgeRepository(Protocol):
    def sync_chunks(self, chunks: list[EmbeddedKnowledgeChunk]) -> IngestionResult: ...

    def search(self, embedding: list[float], limit: int) -> list[RunbookSearchResult]: ...


class RagBase(DeclarativeBase):
    pass


class KnowledgeChunkRecord(RagBase):
    __tablename__ = "knowledge_chunks"

    chunk_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    document_id: Mapped[str] = mapped_column(String(64), index=True)
    title: Mapped[str] = mapped_column(String(200))
    source: Mapped[str] = mapped_column(String(500), index=True)
    category: Mapped[str] = mapped_column(String(100), index=True)
    chunk_index: Mapped[int] = mapped_column(Integer)
    content: Mapped[str] = mapped_column(Text)
    content_hash: Mapped[str] = mapped_column(String(64))
    chunk_metadata: Mapped[dict] = mapped_column("metadata", JSON)
    embedding: Mapped[list[float]] = mapped_column(VECTOR(settings.embedding_dimension))
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class PgVectorKnowledgeRepository:
    def __init__(self, session_factory=SessionLocal) -> None:
        self._session_factory = session_factory

    def sync_chunks(self, chunks: list[EmbeddedKnowledgeChunk]) -> IngestionResult:
        inserted = 0
        updated = 0
        with self._session_factory() as session:
            for chunk in chunks:
                record = session.get(KnowledgeChunkRecord, chunk.chunk_id)
                values = chunk.model_dump()
                metadata = values.pop("metadata")
                if record is None:
                    session.add(
                        KnowledgeChunkRecord(
                            **values,
                            chunk_metadata=metadata,
                        )
                    )
                    inserted += 1
                elif record.content_hash != chunk.content_hash or self._embedding_changed(
                    record.embedding, chunk.embedding
                ):
                    record.document_id = chunk.document_id
                    record.title = chunk.title
                    record.source = chunk.source
                    record.category = chunk.category
                    record.chunk_index = chunk.chunk_index
                    record.content = chunk.content
                    record.content_hash = chunk.content_hash
                    record.chunk_metadata = chunk.metadata
                    record.embedding = chunk.embedding
                    updated += 1
            chunk_ids_by_document: dict[str, set[str]] = {}
            for chunk in chunks:
                chunk_ids_by_document.setdefault(chunk.document_id, set()).add(chunk.chunk_id)
            for document_id, current_ids in chunk_ids_by_document.items():
                session.execute(
                    delete(KnowledgeChunkRecord).where(
                        KnowledgeChunkRecord.document_id == document_id,
                        KnowledgeChunkRecord.chunk_id.not_in(current_ids),
                    )
                )
            session.commit()

        return IngestionResult(
            document_count=len({chunk.document_id for chunk in chunks}),
            chunk_count=len(chunks),
            inserted_count=inserted,
            updated_count=updated,
        )

    def search(self, embedding: list[float], limit: int) -> list[RunbookSearchResult]:
        distance = KnowledgeChunkRecord.embedding.cosine_distance(embedding).label("distance")
        statement = select(KnowledgeChunkRecord, distance).order_by(distance).limit(limit)
        with self._session_factory() as session:
            rows = session.execute(statement).all()
        return [
            RunbookSearchResult(
                title=record.title,
                source=record.source,
                content=record.content,
                similarity=max(-1.0, min(1.0, 1.0 - float(row_distance))),
            )
            for record, row_distance in rows
        ]

    @staticmethod
    def _embedding_changed(stored: object, incoming: list[float]) -> bool:
        stored_values = stored.tolist() if hasattr(stored, "tolist") else list(stored)  # type: ignore[arg-type]
        return len(stored_values) != len(incoming) or any(
            abs(float(current) - expected) > 1e-6
            for current, expected in zip(stored_values, incoming, strict=True)
        )
