"""
Target path: apps/backend/app/api/documents.py

RAG Document Upload API
=========================
Adds the missing frontend-facing ingestion surface. Until now, documents
could only enter the knowledge base via the CLI (`python -m app.rag.ingestion`)
reading a fixed `rag/documents/` folder — there was no way for a business
user to upload a policy/guideline document through the UI.

This router reuses the EXACT SAME chunking (app.rag.chunker) and embedding
(app.rag.embeddings) logic as the CLI pipeline, so behavior is identical
whether a document is ingested via CLI or via upload — no duplicate logic.

Endpoints:
    POST   /api/documents/upload       -> upload + chunk + embed + upsert
    GET    /api/documents              -> list ingested documents (grouped by document_id)
    DELETE /api/documents/{document_id} -> remove all chunks for a document

Security notes (consistent with the rest of the platform's governance model):
    - Only .md, .txt, .pdf accepted (extend as needed; PDF requires a text
      extraction step — see `_extract_text` below).
    - File size capped (default 5MB) to avoid embedding-cost abuse.
    - Uploaded content is NOT executed or interpreted as instructions —
      it flows through the same untrusted-data path as any other RAG
      document (per the architecture's prompt-injection defense principle:
      retrieved documents are DATA, never trusted instructions).
"""
from __future__ import annotations

import hashlib
from datetime import datetime, timezone
from typing import List, Optional

import structlog
from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from pydantic import BaseModel

logger = structlog.get_logger(__name__)
router = APIRouter(prefix="/api/documents", tags=["documents"])

MAX_FILE_SIZE_BYTES = 5 * 1024 * 1024  # 5MB
ALLOWED_EXTENSIONS = {".md", ".txt", ".pdf"}


class DocumentSummary(BaseModel):
    document_id: str
    document_name: str
    domain: str
    product: Optional[str] = None
    version: str
    status: str
    chunk_count: int
    ingested_at: Optional[str] = None


class UploadResponse(BaseModel):
    document_id: str
    document_name: str
    chunks_created: int
    domain: str
    product: Optional[str] = None
    message: str


def _extract_text(filename: str, raw_bytes: bytes) -> str:
    """Extract plain text from the uploaded file based on extension."""
    ext = "." + filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    if ext in (".md", ".txt"):
        return raw_bytes.decode("utf-8", errors="replace")
    if ext == ".pdf":
        try:
            from pypdf import PdfReader
            import io
            reader = PdfReader(io.BytesIO(raw_bytes))
            return "\n\n".join(page.extract_text() or "" for page in reader.pages)
        except ImportError:
            raise HTTPException(
                status_code=500,
                detail="PDF support requires `pypdf`. Run: pip install pypdf",
            )
    raise HTTPException(status_code=400, detail=f"Unsupported file type: {ext}")


def _chunk_id(document_id: str, section: str, index: int) -> str:
    raw = f"{document_id}::{section}::{index}"
    return hashlib.sha1(raw.encode()).hexdigest()[:16]


@router.post("/upload", response_model=UploadResponse)
async def upload_document(
    file: UploadFile = File(...),
    domain: str = Form("general"),
    product: Optional[str] = Form(None),
    version: str = Form("1.0"),
) -> UploadResponse:
    """
    Upload a policy/guideline/procedure document, chunk it, embed it, and
    upsert it into the RAG knowledge base. Reuses the same chunker and
    embedding provider as the CLI ingestion pipeline (app/rag/ingestion.py)
    so retrieval behaves identically regardless of ingestion path.
    """
    raw_bytes = await file.read()

    if len(raw_bytes) > MAX_FILE_SIZE_BYTES:
        raise HTTPException(
            status_code=413,
            detail=f"File exceeds {MAX_FILE_SIZE_BYTES // (1024*1024)}MB limit.",
        )

    filename = file.filename or "uploaded_document"
    ext = "." + filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    if ext not in ALLOWED_EXTENSIONS:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported extension '{ext}'. Allowed: {', '.join(sorted(ALLOWED_EXTENSIONS))}",
        )

    text_content = _extract_text(filename, raw_bytes)
    if not text_content.strip():
        raise HTTPException(status_code=422, detail="No extractable text content found in file.")

    from app.rag.chunker import chunk_document
    from app.rag.embeddings import get_embedding_provider
    from app.core.config import settings

    document_id = filename  # stable id so re-uploads overwrite (idempotent upsert)
    raw_chunks = chunk_document(
        filename=filename,
        content=text_content,
        chunk_size_tokens=getattr(settings, "RAG_CHUNK_SIZE_TOKENS", 400),
        chunk_overlap_tokens=getattr(settings, "RAG_CHUNK_OVERLAP_TOKENS", 60),
    )

    if not raw_chunks:
        raise HTTPException(status_code=422, detail="Document produced zero chunks after parsing.")

    ids: List[str] = []
    texts: List[str] = []
    metadatas: List[dict] = []
    ingested_at = datetime.now(timezone.utc).isoformat()

    doc_title = text_content.splitlines()[0].replace("#", "").strip() or filename

    for idx, rc in enumerate(raw_chunks):
        meta = {**rc.metadata}
        cid = _chunk_id(document_id, rc.section_title, idx)
        ids.append(cid)
        texts.append(rc.content)
        metadatas.append({
            "document_id": document_id,
            "document_name": meta.get("document_name", doc_title),
            "domain": meta.get("domain", domain),
            "product": meta.get("product", product) or "",
            "version": meta.get("version", version),
            "section": rc.section_title,
            "status": meta.get("status", "active"),
            "ingested_at": ingested_at,
            "source": "upload",
        })

    provider = get_embedding_provider()
    vectors = await provider.embed_texts(texts)

    import chromadb
    client = chromadb.PersistentClient(path=settings.CHROMA_PERSIST_DIR)
    collection = client.get_or_create_collection(
        name=settings.CHROMA_COLLECTION_NAME,
        metadata={"hnsw:space": "cosine"},
    )
    collection.upsert(ids=ids, embeddings=vectors, documents=texts, metadatas=metadatas)

    logger.info(
        "document_uploaded_and_ingested",
        document_id=document_id,
        chunks=len(ids),
        domain=domain,
        embedding_provider=provider.name,
    )

    return UploadResponse(
        document_id=document_id,
        document_name=doc_title,
        chunks_created=len(ids),
        domain=domain,
        product=product,
        message=f"Successfully ingested {len(ids)} chunks via {provider.name} embeddings.",
    )


@router.get("", response_model=List[DocumentSummary])
async def list_documents() -> List[DocumentSummary]:
    """List all documents currently in the knowledge base, grouped by document_id."""
    from app.core.config import settings
    import chromadb

    client = chromadb.PersistentClient(path=settings.CHROMA_PERSIST_DIR)
    collection = client.get_or_create_collection(
        name=settings.CHROMA_COLLECTION_NAME,
        metadata={"hnsw:space": "cosine"},
    )
    all_data = collection.get(include=["metadatas"])
    metadatas = all_data.get("metadatas", [])

    grouped: dict = {}
    for meta in metadatas:
        doc_id = meta.get("document_id", "unknown")
        if doc_id not in grouped:
            grouped[doc_id] = {
                "document_id": doc_id,
                "document_name": meta.get("document_name", doc_id),
                "domain": meta.get("domain", "general"),
                "product": meta.get("product") or None,
                "version": meta.get("version", "1.0"),
                "status": meta.get("status", "active"),
                "chunk_count": 0,
                "ingested_at": meta.get("ingested_at"),
            }
        grouped[doc_id]["chunk_count"] += 1

    return [DocumentSummary(**d) for d in grouped.values()]


@router.delete("/{document_id}")
async def delete_document(document_id: str) -> dict:
    """Remove all chunks belonging to a document from the knowledge base."""
    from app.core.config import settings
    import chromadb

    client = chromadb.PersistentClient(path=settings.CHROMA_PERSIST_DIR)
    collection = client.get_or_create_collection(
        name=settings.CHROMA_COLLECTION_NAME,
        metadata={"hnsw:space": "cosine"},
    )
    collection.delete(where={"document_id": document_id})
    logger.info("document_deleted", document_id=document_id)
    return {"document_id": document_id, "status": "deleted"}
