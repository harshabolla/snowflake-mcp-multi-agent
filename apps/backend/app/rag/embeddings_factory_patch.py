"""
PATCH for: apps/backend/app/rag/embeddings.py

Replace the existing `get_embedding_provider()` factory function at the
bottom of the file with this version, which adds a "local" option routing
to the new sentence-transformers provider (local_embeddings.py).
"""

PATCH_TEXT = '''
_provider: Optional[EmbeddingProvider] = None


def get_embedding_provider() -> EmbeddingProvider:
    """
    Factory honoring RAG_EMBEDDING_PROVIDER setting.
    Options:
        "local"  -> LocalSentenceTransformerProvider (zero cloud calls, default)
        "openai" -> OpenAIEmbeddingProvider (requires OPENAI_API_KEY)
    Falls back to the non-semantic local_hash provider only if both fail.
    """
    global _provider
    if _provider is not None:
        return _provider

    from app.core.config import settings

    provider_name = getattr(settings, "RAG_EMBEDDING_PROVIDER", "local").lower()

    if provider_name == "local":
        try:
            from app.rag.local_embeddings import get_local_embedding_provider
            _provider = get_local_embedding_provider()
            logger.info("embedding_provider_selected", provider="local_sentence_transformers")
            return _provider
        except ImportError:
            logger.error(
                "sentence_transformers_not_installed",
                hint="pip install sentence-transformers",
            )

    if provider_name == "openai" and settings.OPENAI_API_KEY and not settings.OPENAI_API_KEY.startswith("sk-REPLACE"):
        model = getattr(settings, "RAG_EMBEDDING_MODEL", "text-embedding-3-small")
        _provider = OpenAIEmbeddingProvider(api_key=settings.OPENAI_API_KEY, model=model)
        logger.info("embedding_provider_selected", provider="openai", model=model)
        return _provider

    _provider = LocalHashEmbeddingProvider()
    logger.warning(
        "embedding_provider_fallback_local_hash",
        reason="Neither local (sentence-transformers) nor openai embeddings "
        "available — using non-semantic hash fallback. Install "
        "sentence-transformers for real local embeddings.",
    )
    return _provider
'''

print("Replace the existing get_embedding_provider() factory at the bottom "
      "of apps/backend/app/rag/embeddings.py with the text in PATCH_TEXT.")
