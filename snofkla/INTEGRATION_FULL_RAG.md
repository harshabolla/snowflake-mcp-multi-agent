# Full RAG Stack Integration Guide
## Chunking + Local Embeddings + Hybrid Search + Reranking + CRAG — all wired together

This completes every RAG capability end-to-end: chunking (already built),
local embeddings (new), hybrid dense+sparse retrieval (new), cross-encoder
reranking (new), and CRAG self-correction (new). Below is the exact,
minimal wiring needed — no other agent/file needs structural changes.

---

## 1. `apps/backend/app/rag/models.py` — add two fields to `DocumentChunk`

Find the `DocumentChunk` class and add:
```python
    score: float = 0.0           # if not already present (hybrid fusion score)
    rerank_score: float = 0.0    # NEW — cross-encoder relevance score
```

## 2. New files — copy in as-is
```
apps/backend/app/rag/local_embeddings.py
apps/backend/app/rag/hybrid_retriever.py
apps/backend/app/rag/reranker.py
apps/backend/app/rag/crag.py
apps/backend/app/providers/azure_openai_provider.py
```

## 3. `apps/backend/app/rag/embeddings.py` — patch the factory

Apply `embeddings_factory_patch.py`'s `PATCH_TEXT` — replaces
`get_embedding_provider()` to default to `"local"` (sentence-transformers)
instead of requiring an OpenAI key.

## 4. `apps/backend/app/core/config.py` — add new settings fields

```python
    # ── Azure OpenAI (same convention as PRISM/UW Assist) ────────────────────
    AZURE_OPENAI_API_KEY: str = ""
    AZURE_OPENAI_ENDPOINT: str = ""
    DEPLOYMENT_NAME: str = ""
    API_VERSION: str = "2024-12-01-preview"

    # ── Local Embeddings ──────────────────────────────────────────────────────
    RAG_EMBEDDING_PROVIDER: str = "local"   # local | openai
    RAG_LOCAL_EMBEDDING_MODEL: str = "BAAI/bge-small-en-v1.5"
    RAG_EMBEDDING_DEVICE: str = "cpu"
    RAG_RERANKER_MODEL: str = "cross-encoder/ms-marco-MiniLM-L-6-v2"
```

## 5. `apps/backend/app/providers/router.py` — register Azure provider

Find where providers are registered/initialized (likely a dict or
if/elif chain keyed by provider name) and add:
```python
from app.providers.azure_openai_provider import build_azure_openai_provider_from_settings

# wherever other providers are added to the registry:
azure_provider = build_azure_openai_provider_from_settings()
if azure_provider:
    self._providers["azure_openai"] = azure_provider
```
Then in `.env`, set any task's `*_PROVIDER` to `azure_openai` to route that
task through gpt-5.6-luna (or whatever DEPLOYMENT_NAME you configure),
e.g.:
```
SQL_PROVIDER=azure_openai
RAG_PROVIDER=azure_openai
REVIEWER_PROVIDER=azure_openai
```

## 6. `apps/backend/app/agents/rag_agent.py` — swap in the full pipeline

Find the current retrieval call (something like):
```python
        res = self.store.search(query=query, domain_filter=domain, product_filter=product, top_k=3)
        if inspect.isawaitable(res):
            res = await res
```

Replace with:
```python
        from app.rag.crag import corrective_retrieve

        crag_result = await corrective_retrieve(
            query=query, domain_filter=domain, product_filter=product, top_k=3,
        )

        if crag_result.action_taken == "no_grounded_knowledge":
            # Explicitly surface — do NOT let the generator hallucinate from nothing.
            state["rag_context"] = {
                "chunks": [],
                "confidence": "none",
                "note": "No sufficiently relevant knowledge found after retrieval and correction.",
            }
            return state

        res = RetrievalResult(
            query=query,
            chunks=crag_result.final_chunks,
            conflict_detected=False,
            conflict_notes=[],
            filters_applied={"method": "crag"},
        )
        # continue with `res` exactly as before — rest of function unchanged
```

This makes `RAGAgent` go through: **hybrid retrieval (dense+BM25 RRF) ->
cross-encoder rerank -> CRAG grading -> (optional one-shot query rewrite +
re-retrieve) -> final chunks**, instead of a single raw vector search.

## 7. `apps/backend/app/rag/ingestion.py` — refresh the BM25 index after ingesting

After the `collection.upsert(...)` call in `ingest_documents()`, add:
```python
    # Keep the BM25 sparse index in sync with what's now in Chroma
    from app.rag.hybrid_retriever import get_hybrid_retriever
    all_data = collection.get(include=["documents", "metadatas"])
    from app.rag.models import DocumentChunk
    all_chunks = [
        DocumentChunk(
            chunk_id=cid, document_id=meta.get("document_id", cid),
            document_name=meta.get("document_name", ""), version=meta.get("version", "1.0"),
            domain=meta.get("domain", "general"), product=meta.get("product"),
            section=meta.get("section", ""), content=doc, status=meta.get("status", "active"),
            is_active=True, keywords=[],
        )
        for cid, doc, meta in zip(all_data["ids"], all_data["documents"], all_data["metadatas"])
    ]
    get_hybrid_retriever().refresh_bm25_index(all_chunks)
    print(f"BM25 sparse index refreshed with {len(all_chunks)} chunks.")
```
Also call this same refresh at the end of `app/api/documents.py`'s
`upload_document()` endpoint, so uploaded docs are searchable via hybrid
search immediately (not just dense).

## 8. `requirements.txt` additions
```
sentence-transformers>=2.7.0
rank-bm25>=0.2.2   # optional — not actually used (BM25Index is self-contained,
                   # no external dependency), kept here only if you prefer
                   # swapping to the library implementation later.
```
Note: `hybrid_retriever.py`'s `BM25Index` is implemented from scratch with
no external dependency (just `math`/`re` from stdlib) — so `rank-bm25` is
NOT required to run this. `sentence-transformers` IS required (powers both
local embeddings and the cross-encoder reranker).

## 9. First-run model downloads (one-time, then cached)
```bash
python -c "from sentence_transformers import SentenceTransformer; SentenceTransformer('BAAI/bge-small-en-v1.5')"
python -c "from sentence_transformers import CrossEncoder; CrossEncoder('cross-encoder/ms-marco-MiniLM-L-6-v2')"
```
Run these once after `pip install sentence-transformers` to pre-download
both models (~130MB + ~80MB) before your first real query, so the first
chat request isn't slowed down by a cold download.

## 10. End-to-end test
```bash
python -m app.rag.ingestion          # re-run ingestion so BM25 index builds
python -c "
import asyncio
from app.rag.crag import corrective_retrieve
result = asyncio.run(corrective_retrieve('What is the commercial discount cap policy?', domain_filter='commercial'))
print('Action:', result.action_taken, '| Confidence:', result.overall_confidence)
for c in result.final_chunks:
    print(f'  [{c.rerank_score:.3f}] {c.document_name} / {c.section}')
"
```
Expect `action_taken='accepted'`, `overall_confidence` of `high`/`medium`,
and chunks sorted by descending `rerank_score`.
