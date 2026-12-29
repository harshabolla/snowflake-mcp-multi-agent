"""
PATCH for: apps/backend/app/core/config.py

Add these fields inside the Settings class (anywhere after the existing
"# ── Vector Store" block). Without this, the new RAG_* env vars in .env
are silently ignored (Pydantic `extra="ignore"` drops unknown keys) and
the ingestion pipeline/embeddings.py will fall back to defaults instead
of reading your .env.

------------------------------------------------------------------------
Find this block in config.py:

    # ── Vector Store ──────────────────────────────────────────────────────────
    VECTOR_STORE: str = "local"  # local | chroma | faiss
    CHROMA_PERSIST_DIR: str = "./data/chroma"
    CHROMA_COLLECTION_NAME: str = "opella_knowledge"

Replace it with:
------------------------------------------------------------------------
"""

PATCH_TEXT = '''
    # ── Vector Store ──────────────────────────────────────────────────────────
    VECTOR_STORE: str = "local"  # local | chroma | faiss
    CHROMA_PERSIST_DIR: str = "./data/chroma"
    CHROMA_COLLECTION_NAME: str = "opella_knowledge"

    # ── RAG Ingestion & Embeddings ────────────────────────────────────────────
    RAG_EMBEDDING_PROVIDER: str = "openai"  # openai | local_hash
    RAG_EMBEDDING_MODEL: str = "text-embedding-3-small"
    RAG_CHUNK_SIZE_TOKENS: int = 400
    RAG_CHUNK_OVERLAP_TOKENS: int = 60
    RAG_TOP_K: int = 5
    RAG_MIN_SCORE: float = 0.15
    RAG_DOCUMENTS_DIR: str = "./rag/documents"
'''

print("Apply the text in PATCH_TEXT by replacing the '# ── Vector Store' "
      "block in apps/backend/app/core/config.py")
