"""Mindshelf REST API connector.

Queries Mindshelf's search endpoint and converts results into SearchResults
that can be merged with FAISS results.
"""

from __future__ import annotations

import requests

from prebrief.config import load_config
from prebrief.searcher import SearchResult

CONNECT_TIMEOUT = 0.3  # seconds — fail fast if Mindshelf isn't running
READ_TIMEOUT = 1  # seconds — keep total hook time within budget after sleep


def search_mindshelf(query: str, limit: int = 5) -> list[SearchResult]:
    """Query Mindshelf's search API and return results as SearchResults.

    Returns empty list if Mindshelf is unavailable or disabled.
    Uses a short connect timeout so unreachable servers don't block the hook.
    """
    config = load_config()
    ms_config = config["sources"].get("mindshelf", {})

    if not ms_config.get("enabled", False):
        return []

    base_url = ms_config.get("url", "http://localhost:8002").rstrip("/")

    try:
        resp = requests.get(
            f"{base_url}/api/notes/search",
            params={"query": query, "limit": limit},
            timeout=(CONNECT_TIMEOUT, READ_TIMEOUT),
        )
        resp.raise_for_status()
        data = resp.json()
    except (requests.RequestException, ValueError):
        return []

    results = []
    for item in data.get("results", []):
        # Normalize Mindshelf's score (0-1) to be comparable with FAISS scores
        score = float(item.get("score", 0.0))
        # Mindshelf scores may use a different scale; normalize conservatively
        normalized_score = min(score, 1.0)

        title = item.get("title", "Untitled")
        content = item.get("content", "")

        results.append(
            SearchResult(
                score=normalized_score,
                text=content,
                source=f"mindshelf:{item.get('id', 'unknown')}",
                section=title,
                skill_name=title,
                chunk_type="mindshelf_note",
                parent_desc="",
            )
        )

    return results
