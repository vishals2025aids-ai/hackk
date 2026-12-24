from typing import Any

from app.ai.tools.base import ToolExecutionError
from app.rag.retriever import RunbookRetriever
from app.rag.schemas import SearchRunbooksArguments


def search_runbooks(
    arguments: SearchRunbooksArguments,
    retriever: RunbookRetriever,
) -> dict[str, Any]:
    try:
        results = retriever.search(arguments.query, arguments.limit)
    except (ValueError, RuntimeError) as exc:
        raise ToolExecutionError("Runbook search is temporarily unavailable") from exc
    return {"results": [result.model_dump() for result in results]}
