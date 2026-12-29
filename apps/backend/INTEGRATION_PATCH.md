# Integration Patch — Wiring Real RAG into the Existing Codebase

Minimal, surgical changes only. Nothing else in the pipeline (RAGAgent,
rag_tools.py, GuidelineAgent, supervisor graph) needs to change — the
`get_knowledge_store()` factory is the single seam, exactly as the
Dependency Inversion pattern already in your codebase intends.

---

## 1. `apps/backend/app/core/config.py`
Add the fields in `config_patch.py` (included in this delivery) to the
`Settings` class. Without this, `.env` RAG_* values are silently dropped.

## 2. `apps/backend/app/rag/vector_store.py`
Change ONLY the factory function at the bottom of the file from:

```python
_knowledge_store: Optional[EnterpriseKnowledgeStore] = None

def get_knowledge_store() -> EnterpriseKnowledgeStore:
    global _knowledge_store
    if _knowledge_store is None:
        _knowledge_store = EnterpriseKnowledgeStore()
        _knowledge_store.initialize()
    return _knowledge_store
```

to:

```python
_knowledge_store = None

def get_knowledge_store():
    """
    Returns ChromaKnowledgeStore (real embeddings, persistent) when
    VECTOR_STORE=chroma, otherwise falls back to the original in-memory
    TF-IDF EnterpriseKnowledgeStore (VECTOR_STORE=local). Both expose the
    same `search()` contract so callers never need to know which is active.
    """
    global _knowledge_store
    if _knowledge_store is not None:
        return _knowledge_store

    from app.core.config import settings
    if getattr(settings, "VECTOR_STORE", "local") == "chroma":
        try:
            from app.rag.chroma_store import get_chroma_store
            _knowledge_store = get_chroma_store()
            logger.info("knowledge_store_backend_selected", backend="chroma")
            return _knowledge_store
        except Exception as e:
            logger.error(
                "chroma_store_init_failed_falling_back_to_local",
                error=str(e),
            )
    _knowledge_store = EnterpriseKnowledgeStore()
    _knowledge_store.initialize()
    logger.info("knowledge_store_backend_selected", backend="local_tfidf")
    return _knowledge_store
```

This preserves the old path completely (nothing breaks if chromadb isn't
installed or VECTOR_STORE=local) while enabling the new one.

## 3. `apps/backend/app/agents/rag_agent.py`
ChromaKnowledgeStore.search() is `async` (real embedding calls require
I/O), but the legacy store's `search()` is sync. One-line change to
handle both without branching logic:

Find:
```python
        res = self.store.search(
            query=query,
            domain_filter=domain,
            product_filter=product,
            top_k=3,
        )
```

Replace with:
```python
        import inspect
        res = self.store.search(
            query=query,
            domain_filter=domain,
            product_filter=product,
            top_k=3,
        )
        if inspect.isawaitable(res):
            res = await res
```

## 4. `apps/backend/requirements.txt`
Add:
```
chromadb>=0.4.22
tiktoken>=0.5.2
```
(`tiktoken` is optional — `chunker.py` falls back to word-count
approximation if it isn't installed, but token-accurate chunking is
worth the small dependency.)

## 5. Run the ingestion pipeline
```bash
cd apps/backend
pip install -r requirements.txt
python -m app.rag.ingestion --dry-run      # sanity check chunking first
python -m app.rag.ingestion                 # real run — embeds + persists
```

Expected output: `Collection now has N total chunks.` where N is the sum
of all chunks across every `.md` file in `rag/documents/`.

## 6. Add more documents
Drop new `.md` files into `rag/documents/`. Optionally prepend YAML
frontmatter for authoritative metadata instead of keyword-guessing:

```markdown
---
domain: supply_chain
product: Doliprane
version: 1.0
status: active
---

# Doliprane Cold-Chain Handling SOP
...
```

Then re-run `python -m app.rag.ingestion` — it's idempotent (same
`chunk_id` = same upsert, no duplicates).
