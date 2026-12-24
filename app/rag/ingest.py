import hashlib
import json
import logging
import re
from pathlib import Path
from time import perf_counter

from app.core.config import settings
from app.db.init_db import initialize_rag_database
from app.observability.logging import configure_logging, log_event
from app.rag.embeddings import EmbeddingProvider, build_embedding_provider
from app.rag.repository import KnowledgeRepository, PgVectorKnowledgeRepository
from app.rag.schemas import EmbeddedKnowledgeChunk, IngestionResult, KnowledgeChunk


def discover_markdown_files(knowledge_root: Path) -> list[Path]:
    root = knowledge_root.resolve()
    if not root.is_dir():
        raise FileNotFoundError(f"Knowledge directory does not exist: {root}")
    return sorted(
        path
        for path in root.rglob("*.md")
        if path.is_file() and path.resolve().is_relative_to(root)
    )


def _document_title(text: str, path: Path) -> str:
    for line in text.splitlines():
        match = re.match(r"^#\s+(.+)$", line.strip())
        if match:
            return match.group(1).strip()
    return path.stem.replace("_", " ").title()


def _paragraph_chunks(text: str, max_chars: int) -> list[str]:
    paragraphs = [part.strip() for part in re.split(r"\n\s*\n", text) if part.strip()]
    normalized: list[str] = []
    for paragraph in paragraphs:
        if len(paragraph) <= max_chars:
            normalized.append(paragraph)
            continue
        normalized.extend(
            paragraph[offset : offset + max_chars].strip()
            for offset in range(0, len(paragraph), max_chars)
            if paragraph[offset : offset + max_chars].strip()
        )

    chunks: list[str] = []
    current: list[str] = []
    current_length = 0
    for paragraph in normalized:
        separator_length = 2 if current else 0
        if current and current_length + separator_length + len(paragraph) > max_chars:
            chunks.append("\n\n".join(current))
            current = []
            current_length = 0
        current.append(paragraph)
        current_length += separator_length + len(paragraph)
    if current:
        chunks.append("\n\n".join(current))
    return chunks


def build_document_chunks(
    path: Path,
    knowledge_root: Path,
    *,
    max_chars: int,
) -> list[KnowledgeChunk]:
    root = knowledge_root.resolve()
    resolved_path = path.resolve()
    if not resolved_path.is_relative_to(root) or resolved_path.suffix.lower() != ".md":
        raise ValueError("Only Markdown files inside the approved knowledge directory are allowed")

    text = resolved_path.read_text(encoding="utf-8")
    relative_path = resolved_path.relative_to(root)
    source = (Path(root.name) / relative_path).as_posix()
    category = relative_path.parts[0] if len(relative_path.parts) > 1 else "general"
    title = _document_title(text, resolved_path)
    document_id = hashlib.sha256(source.encode("utf-8")).hexdigest()
    chunks: list[KnowledgeChunk] = []
    for index, content in enumerate(_paragraph_chunks(text, max_chars)):
        chunk_id = hashlib.sha256(f"{document_id}:{index}".encode()).hexdigest()
        content_hash = hashlib.sha256(content.encode("utf-8")).hexdigest()
        metadata = {
            "title": title,
            "source": source,
            "category": category,
            "chunk_index": index,
        }
        chunks.append(
            KnowledgeChunk(
                chunk_id=chunk_id,
                document_id=document_id,
                title=title,
                source=source,
                category=category,
                chunk_index=index,
                content=content,
                content_hash=content_hash,
                metadata=metadata,
            )
        )
    return chunks


def ingest_knowledge(
    knowledge_root: Path,
    embeddings: EmbeddingProvider,
    repository: KnowledgeRepository,
    *,
    chunk_size_chars: int,
) -> IngestionResult:
    started_at = perf_counter()
    files = discover_markdown_files(knowledge_root)
    log_event(logging.INFO, "rag_ingestion_started", document_count=len(files))
    chunks = [
        chunk
        for path in files
        for chunk in build_document_chunks(
            path,
            knowledge_root,
            max_chars=chunk_size_chars,
        )
    ]
    vectors = embeddings.embed_documents([chunk.content for chunk in chunks])
    if len(vectors) != len(chunks):
        raise ValueError("Embedding provider returned an unexpected vector count")
    embedded_chunks = [
        EmbeddedKnowledgeChunk(**chunk.model_dump(), embedding=vector)
        for chunk, vector in zip(chunks, vectors, strict=True)
    ]
    result = repository.sync_chunks(embedded_chunks)
    log_event(
        logging.INFO,
        "rag_ingestion_completed",
        document_count=result.document_count,
        chunk_count=result.chunk_count,
        inserted_count=result.inserted_count,
        updated_count=result.updated_count,
        duration_ms=round((perf_counter() - started_at) * 1000, 3),
    )
    return result


def main() -> None:
    configure_logging()
    initialize_rag_database()
    result = ingest_knowledge(
        settings.knowledge_directory,
        build_embedding_provider(),
        PgVectorKnowledgeRepository(),
        chunk_size_chars=settings.rag_chunk_size_chars,
    )
    print(json.dumps(result.model_dump(), separators=(",", ":")))


if __name__ == "__main__":
    main()
