"""
Target path: apps/backend/app/rag/chunker.py

Document Chunker — Markdown-aware, token-bounded chunking with overlap
========================================================================
Two-pass strategy:
  1. Split on Markdown '## ' headings (preserves section semantics —
     same as the existing vector_store.py behavior).
  2. Within any section that still exceeds RAG_CHUNK_SIZE_TOKENS, do a
     secondary token-bounded split with overlap so no chunk is too large
     for the embedding model's effective context and retrieval granularity
     stays consistent.

Also extracts optional YAML frontmatter for authoritative metadata
(domain, product, country, version, effective_from/to) instead of
guessing everything from filename/content keywords.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

try:
    import tiktoken
    _ENC = tiktoken.get_encoding("cl100k_base")

    def _count_tokens(text: str) -> int:
        return len(_ENC.encode(text))

    def _token_slices(text: str, size: int, overlap: int) -> List[str]:
        tokens = _ENC.encode(text)
        slices = []
        step = max(size - overlap, 1)
        for start in range(0, len(tokens), step):
            chunk_tokens = tokens[start : start + size]
            slices.append(_ENC.decode(chunk_tokens))
            if start + size >= len(tokens):
                break
        return slices

except ImportError:
    # Graceful fallback if tiktoken isn't installed: approximate tokens as words.
    def _count_tokens(text: str) -> int:
        return len(text.split())

    def _token_slices(text: str, size: int, overlap: int) -> List[str]:
        words = text.split()
        slices = []
        step = max(size - overlap, 1)
        for start in range(0, len(words), step):
            slices.append(" ".join(words[start : start + size]))
            if start + size >= len(words):
                break
        return slices


_FRONTMATTER_RE = re.compile(r"^---\s*\n(.*?)\n---\s*\n", re.DOTALL)


@dataclass
class RawChunk:
    section_title: str
    content: str
    metadata: Dict[str, Any] = field(default_factory=dict)


def parse_frontmatter(content: str) -> tuple[Dict[str, Any], str]:
    """
    Extract simple `key: value` YAML frontmatter (if present).
    Returns (metadata_dict, remaining_content).
    Supports: domain, product, country, version, effective_from, effective_to, status
    """
    match = _FRONTMATTER_RE.match(content)
    if not match:
        return {}, content
    fm_block = match.group(1)
    remaining = content[match.end():]
    meta: Dict[str, Any] = {}
    for line in fm_block.splitlines():
        line = line.strip()
        if not line or ":" not in line:
            continue
        key, _, val = line.partition(":")
        meta[key.strip().lower()] = val.strip().strip('"').strip("'")
    return meta, remaining


def chunk_document(
    filename: str,
    content: str,
    chunk_size_tokens: int = 400,
    chunk_overlap_tokens: int = 60,
) -> List[RawChunk]:
    """
    Chunk a markdown document into section-aware, token-bounded pieces.
    """
    frontmatter, body = parse_frontmatter(content)
    lines = body.splitlines()
    doc_title = lines[0].replace("#", "").strip() if lines else filename

    # Pass 1: split on '## ' headings
    sections = re.split(r"\n(?=##\s+)", body)
    raw_chunks: List[RawChunk] = []

    for idx, sec in enumerate(sections):
        sec_lines = sec.strip().splitlines()
        if not sec_lines:
            continue
        sec_title = sec_lines[0].replace("##", "").strip() if sec_lines[0].startswith("##") else doc_title
        sec_content = "\n".join(sec_lines)

        # Pass 2: enforce token bound with overlap for long sections
        if _count_tokens(sec_content) <= chunk_size_tokens:
            raw_chunks.append(RawChunk(section_title=sec_title, content=sec_content, metadata=dict(frontmatter)))
        else:
            for sub_idx, piece in enumerate(
                _token_slices(sec_content, chunk_size_tokens, chunk_overlap_tokens)
            ):
                raw_chunks.append(
                    RawChunk(
                        section_title=f"{sec_title} (part {sub_idx + 1})",
                        content=piece,
                        metadata=dict(frontmatter),
                    )
                )

    return raw_chunks
