"""Hybrid search: FAISS semantic search + keyword boost."""

from __future__ import annotations

import re
from dataclasses import dataclass

import numpy as np

from prebrief.config import load_config
from prebrief.embedder import embed_single
from prebrief.indexer import load_index


@dataclass
class SearchResult:
    """A single search result with combined score and metadata."""

    score: float  # Combined similarity score (0-1)
    text: str
    source: str
    section: str
    skill_name: str
    chunk_type: str
    parent_desc: str


def search(query: str, top_k: int | None = None) -> list[SearchResult]:
    """Search the FAISS index with hybrid semantic + keyword scoring.

    Pass 1: Embed query, search FAISS by cosine similarity.
    Pass 2: Boost scores when query words appear in metadata.
    """
    config = load_config()
    if top_k is None:
        top_k = config["search"]["top_k"]
    keyword_boost = config["search"]["keyword_boost"]

    index, metadata = load_index()
    if index is None or index.ntotal == 0:
        return []

    # Pass 1: Semantic search
    query_vec = embed_single(query).reshape(1, -1)
    # Search more than top_k to allow keyword reranking
    search_k = min(index.ntotal, top_k * 3)
    scores, indices = index.search(query_vec, search_k)

    # Pass 2: Keyword boost
    query_words = _extract_words(query)
    results: list[SearchResult] = []

    for score, idx in zip(scores[0], indices[0]):
        if idx < 0:  # FAISS returns -1 for empty slots
            continue
        meta = metadata[idx]

        # Keyword boost: check if query words appear in skill_name, section, tags
        boost = 0.0
        meta_words = _extract_words(
            f"{meta['skill_name']} {meta['section']} {' '.join(meta.get('tags', []))}"
        )
        overlap = query_words & meta_words
        if overlap:
            boost = keyword_boost * len(overlap) / max(len(query_words), 1)

        combined = float(score) + boost

        results.append(
            SearchResult(
                score=min(combined, 1.0),  # Cap at 1.0
                text=meta["text"],
                source=meta["source"],
                section=meta["section"],
                skill_name=meta["skill_name"],
                chunk_type=meta["chunk_type"],
                parent_desc=meta.get("parent_desc", ""),
            )
        )

    # Sort by combined score descending, take top_k
    results.sort(key=lambda r: r.score, reverse=True)
    return results[:top_k]


def _extract_words(text: str) -> set[str]:
    """Extract lowercase words from text for keyword matching."""
    return set(re.findall(r"[a-z0-9]+", text.lower()))
