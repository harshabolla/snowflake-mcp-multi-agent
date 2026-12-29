"""
Target path: apps/backend/app/providers/azure_openai_provider.py

Azure OpenAI Provider — reuses the SAME Azure agentic setup as PRISM/UW Assist.
================================================================================
Variable naming matches PRISM's config/app_config.py EXACTLY so you can reuse
the same Azure resource / deployment (e.g. gpt-5.6-luna) without renaming
anything in Azure Portal:

    AZURE_OPENAI_API_KEY
    AZURE_OPENAI_ENDPOINT
    DEPLOYMENT_NAME          (e.g. "gpt-5.6-luna")
    API_VERSION              (e.g. "2024-12-01-preview")

Unlike the public OpenAI provider (openai_provider.py) which uses `model=`
and the public api.openai.com base, Azure OpenAI requires:
    - a resource-specific endpoint (azure_endpoint)
    - an api_version
    - the DEPLOYMENT NAME instead of the model name in the `model=` parameter
      of chat.completions.create() (Azure routes by deployment, not model id)

This conforms to the same LLMProvider ABC as every other provider
(openai_provider.py, anthropic_provider.py, etc.) — zero changes needed in
agents or model_router.py beyond registering this provider.
"""
from __future__ import annotations

from typing import AsyncIterator, Optional

import structlog

from app.providers.base import LLMProvider
from app.providers.types import LLMRequest, LLMResponse, TokenUsage

logger = structlog.get_logger(__name__)

_PLACEHOLDER_MARKERS = ("REPLACE_ME", "your-key", "xxxx", "changeme")


def _looks_like_placeholder(value: Optional[str]) -> bool:
    if not value:
        return True
    return any(marker.lower() in value.lower() for marker in _PLACEHOLDER_MARKERS)


class AzureOpenAIProvider(LLMProvider):
    """
    Azure OpenAI provider targeting the same resource/deployment pattern used
    in PRISM/UW Assist. DEPLOYMENT_NAME is the Azure deployment name (e.g.
    "gpt-5.6-luna"), NOT a public OpenAI model id — Azure resolves the actual
    underlying model from the deployment itself.
    """

    name = "azure_openai"

    def __init__(
        self,
        api_key: str,
        azure_endpoint: str,
        deployment_name: str,
        api_version: str = "2024-12-01-preview",
    ) -> None:
        if _looks_like_placeholder(api_key) or _looks_like_placeholder(azure_endpoint):
            raise RuntimeError(
                "AzureOpenAIProvider requires real AZURE_OPENAI_API_KEY and "
                "AZURE_OPENAI_ENDPOINT values — placeholder/empty values detected."
            )
        self._api_key = api_key
        self._azure_endpoint = azure_endpoint.rstrip("/")
        self._deployment_name = deployment_name
        self._api_version = api_version
        self._client = None
        self._async_client = None

    def _get_client(self):
        if self._async_client is None:
            from openai import AsyncAzureOpenAI
            self._async_client = AsyncAzureOpenAI(
                api_key=self._api_key,
                azure_endpoint=self._azure_endpoint,
                api_version=self._api_version,
            )
        return self._async_client

    async def health(self) -> dict:
        try:
            client = self._get_client()
            await client.chat.completions.create(
                model=self._deployment_name,
                messages=[{"role": "user", "content": "ping"}],
                max_tokens=1,
            )
            return {"status": "healthy", "provider": self.name, "deployment": self._deployment_name}
        except Exception as e:
            logger.error("azure_openai_health_check_failed", error=str(e))
            return {"status": "unhealthy", "provider": self.name, "error": str(e)}

    async def generate(self, request: LLMRequest) -> LLMResponse:
        client = self._get_client()
        messages = [{"role": m.role, "content": m.content} for m in request.messages]

        kwargs = dict(
            model=self._deployment_name,  # Azure routes by deployment name, not model id
            messages=messages,
            temperature=request.temperature if request.temperature is not None else 0.1,
            max_tokens=request.max_tokens or 4096,
        )
        if request.response_format == "json":
            kwargs["response_format"] = {"type": "json_object"}

        resp = await client.chat.completions.create(**kwargs)
        choice = resp.choices[0]
        usage = resp.usage

        return LLMResponse(
            content=choice.message.content or "",
            model=self._deployment_name,
            provider=self.name,
            finish_reason=choice.finish_reason,
            usage=TokenUsage(
                prompt_tokens=usage.prompt_tokens if usage else 0,
                completion_tokens=usage.completion_tokens if usage else 0,
                total_tokens=usage.total_tokens if usage else 0,
            ),
        )

    async def stream(self, request: LLMRequest) -> AsyncIterator[str]:
        client = self._get_client()
        messages = [{"role": m.role, "content": m.content} for m in request.messages]

        stream = await client.chat.completions.create(
            model=self._deployment_name,
            messages=messages,
            temperature=request.temperature if request.temperature is not None else 0.1,
            max_tokens=request.max_tokens or 4096,
            stream=True,
        )
        async for chunk in stream:
            if chunk.choices and chunk.choices[0].delta.content:
                yield chunk.choices[0].delta.content


def build_azure_openai_provider_from_settings() -> Optional[AzureOpenAIProvider]:
    """
    Factory reading the EXACT same env var names as PRISM/UW Assist's
    config/app_config.py, so you can point this at the same Azure resource.
    Returns None (not raises) if Azure isn't configured, so the ModelRouter
    can gracefully skip it in the fallback chain.
    """
    from app.core.config import settings

    api_key = getattr(settings, "AZURE_OPENAI_API_KEY", None)
    endpoint = getattr(settings, "AZURE_OPENAI_ENDPOINT", None)
    deployment = getattr(settings, "DEPLOYMENT_NAME", None)
    api_version = getattr(settings, "API_VERSION", "2024-12-01-preview")

    if _looks_like_placeholder(api_key) or _looks_like_placeholder(endpoint) or not deployment:
        logger.warning(
            "azure_openai_not_configured",
            hint="Set AZURE_OPENAI_API_KEY / AZURE_OPENAI_ENDPOINT / DEPLOYMENT_NAME in .env",
        )
        return None

    return AzureOpenAIProvider(
        api_key=api_key,
        azure_endpoint=endpoint,
        deployment_name=deployment,
        api_version=api_version,
    )
