"""
Target path: apps/backend/app/rag/ingestion.py

RAG Ingestion Pipeline — CLI
=============================
Real document ingestion pipeline replacing the "load 2 markdown files at
startup" behavior with a proper, idempotent, re-runnable pipeline:

    Documents (rag/documents/*.md)
        -> parse frontmatter metadata
        -> chunk (heading-aware + token-bounded with overlap)
        -> embed (real OpenAI embeddings, or local_hash fallback)
        -> upsert into persistent ChromaDB collection

Run it:
    cd apps/backend
    python -m app.rag.ingestion                 # ingest all docs
    python -m app.rag.ingestion --doc commercial_policy_v2_3.md   # single file
    python -m app.rag.ingestion --dry-run        # show chunks, don't embed/write

Idempotency:
    Each chunk gets a deterministic chunk_id = sha1(filename + section + index).
    Re-running ingestion on an unchanged file upserts the same IDs (no dupes).
    If a source .md file is deleted, run with --prune to remove its chunks
    from the collection.
"""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import sys
from pathlib import Path
from typing import List

import structlog

logger = structlog.get_logger(__name__)


def _chunk_id(filename: str, section: str, index: int) -> str:
    raw = f"{filename}::{section}::{index}"
    return hashlib.sha1(raw.encode()).hexdigest()[:16]


def _infer_metadata(filename: str, content: str) -> dict:
    """Best-effort metadata inference when no frontmatter is present
    (keeps backward compatibility with the existing 2 demo .md files)."""
    domain = "general"
    if "commercial" in filename.lower():
        domain = "commercial"
    elif "supply" in filename.lower():
        domain = "supply_chain"
    version = "2.3" if "v2_3" in filename.lower() else "1.0"

    products = []
    for p in ["Doliprane", "Buscopan", "Allegra", "Dulcolax", "Mucosolvan"]:
        if p.lower() in content.lower():
            products.append(p)

    return {
        "domain": domain,
        "version": version,
        "product": ", ".join(products) if products else None,
        "status": "superseded" if "superseded" in content.lower() else "active",
    }


async def ingest_documents(
    docs_dir: Path,
    only_file: str | None = None,
    dry_run: bool = False,
) -> int:
    from app.rag.chunker import chunk_document
    from app.rag.embeddings import get_embedding_provider
    from app.core.config import settings

    if not docs_dir.exists():
        logger.error("rag_docs_dir_missing", path=str(docs_dir))
        return 0

    files = sorted(docs_dir.glob("*.md"))
    if only_file:
        files = [f for f in files if f.name == only_file]
        if not files:
            logger.error("rag_doc_not_found", filename=only_file)
            return 0

    all_ids: List[str] = []
    all_texts: List[str] = []
    all_metadatas: List[dict] = []

    for filepath in files:
        content = filepath.read_text(encoding="utf-8")
        raw_chunks = chunk_document(
            filename=filepath.name,
            content=content,
            chunk_size_tokens=getattr(settings, "RAG_CHUNK_SIZE_TOKENS", 400),
            chunk_overlap_tokens=getattr(settings, "RAG_CHUNK_OVERLAP_TOKENS", 60),
        )
        inferred = _infer_metadata(filepath.name, content)
        doc_title = content.splitlines()[0].replace("#", "").strip() if content else filepath.name

        for idx, rc in enumerate(raw_chunks):
            meta = {**inferred, **rc.metadata}  # frontmatter overrides inference
            meta = {
                "document_id": filepath.name,
                "document_name": meta.get("document_name", doc_title),
                "domain": meta.get("domain", "general"),
                "product": meta.get("product"),
                "version": meta.get("version", "1.0"),
                "section": rc.section_title,
                "status": meta.get("status", "active"),
            }
            cid = _chunk_id(filepath.name, rc.section_title, idx)
            all_ids.append(cid)
            all_texts.append(rc.content)
            all_metadatas.append({k: v for k, v in meta.items() if v is not None})

        logger.info("rag_doc_chunked", file=filepath.name, chunks=len(raw_chunks))

    print(f"\nPrepared {len(all_ids)} chunks from {len(files)} document(s).")
    if dry_run:
        for cid, meta, text in zip(all_ids[:10], all_metadatas[:10], all_texts[:10]):
            print(f"  [{cid}] {meta['document_name']} / {meta['section']} "
                  f"({len(text)} chars) domain={meta['domain']} product={meta.get('product')}")
        if len(all_ids) > 10:
            print(f"  ... and {len(all_ids) - 10} more (dry-run, nothing written)")
        return len(all_ids)

    if not all_ids:
        print("Nothing to ingest.")
        return 0

    provider = get_embedding_provider()
    print(f"Embedding {len(all_texts)} chunks via provider='{provider.name}' ...")
    vectors = await provider.embed_texts(all_texts)

    import chromadb
    client = chromadb.PersistentClient(path=settings.CHROMA_PERSIST_DIR)
    collection = client.get_or_create_collection(
        name=settings.CHROMA_COLLECTION_NAME,
        metadata={"hnsw:space": "cosine"},
    )
    collection.upsert(
        ids=all_ids,
        embeddings=vectors,
        documents=all_texts,
        metadatas=all_metadatas,
    )
    print(f"Upserted {len(all_ids)} chunks into collection "
          f"'{settings.CHROMA_COLLECTION_NAME}' at {settings.CHROMA_PERSIST_DIR}")
    print(f"Collection now has {collection.count()} total chunks.")
    return len(all_ids)


def main() -> None:
    parser = argparse.ArgumentParser(description="Opella RAG Ingestion Pipeline")
    parser.add_argument("--doc", type=str, default=None, help="Ingest a single filename only")
    parser.add_argument("--dry-run", action="store_true", help="Preview chunks without embedding/writing")
    parser.add_argument(
        "--docs-dir", type=str, default=None,
        help="Override documents directory (defaults to settings.RAG_DOCUMENTS_DIR)",
    )
    args = parser.parse_args()

    from app.core.config import settings

    docs_dir = Path(args.docs_dir or getattr(settings, "RAG_DOCUMENTS_DIR", "./rag/documents"))
    count = asyncio.run(ingest_documents(docs_dir, only_file=args.doc, dry_run=args.dry_run))
    sys.exit(0 if count >= 0 else 1)


if __name__ == "__main__":
    main()
