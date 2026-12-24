from app.ai.client import LLMClient, MissingLLMConfigurationError
from app.ai.providers.baseten import BasetenLLMClient
from app.ai.providers.groq import GroqLLMClient
from app.core.config import settings


def build_llm_client() -> LLMClient:
    provider = settings.llm_provider.strip().lower()
    if provider == "baseten":
        api_key = (
            settings.baseten_api_key.get_secret_value().strip()
            if settings.baseten_api_key is not None
            else ""
        )
        model = settings.baseten_model.strip()
        if not api_key or not model:
            raise MissingLLMConfigurationError(
                "The LLM provider is not configured; set BASETEN_API_KEY and BASETEN_MODEL"
            )
        return BasetenLLMClient(
            api_key=api_key,
            model=model,
            base_url=settings.baseten_base_url,
            timeout_seconds=settings.llm_timeout_seconds,
        )

    if provider != "groq":
        raise MissingLLMConfigurationError("Unsupported LLM_PROVIDER; expected baseten or groq")
    api_key = (
        settings.groq_api_key.get_secret_value().strip()
        if settings.groq_api_key is not None
        else ""
    )
    model = settings.groq_model.strip()
    if not api_key or not model:
        raise MissingLLMConfigurationError(
            "The LLM provider is not configured; set GROQ_API_KEY and GROQ_MODEL"
        )
    return GroqLLMClient(
        api_key=api_key,
        model=model,
        timeout_seconds=settings.llm_timeout_seconds,
    )
