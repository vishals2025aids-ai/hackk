from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class KnowledgeChunk(StrictModel):
    chunk_id: str
    document_id: str
    title: str
    source: str
    category: str
    chunk_index: int = Field(ge=0)
    content: str
    content_hash: str
    metadata: dict[str, Any]


class EmbeddedKnowledgeChunk(KnowledgeChunk):
    embedding: list[float]


class IngestionResult(StrictModel):
    document_count: int = Field(ge=0)
    chunk_count: int = Field(ge=0)
    inserted_count: int = Field(ge=0)
    updated_count: int = Field(ge=0)


class RunbookSearchResult(StrictModel):
    title: str
    source: str
    content: str
    similarity: float = Field(ge=-1.0, le=1.0)


class SearchRunbooksArguments(StrictModel):
    query: str = Field(min_length=3, max_length=500)
    limit: int = Field(default=5, ge=1, le=10)

    @field_validator("query")
    @classmethod
    def reject_blank_query(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("query must not be blank")
        return value
