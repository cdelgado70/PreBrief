"""FAISS index builder and persistence.

Builds an IndexFlatIP (inner product = cosine similarity on normalized vectors)
from chunked SKILL.md sections. Stores the index + metadata side-by-side.
"""

from __future__ import annotations

import json
import time
from pathlib import Path

import faiss
import numpy as np

from prebrief.chunker import Chunk
from prebrief.config import INDEX_DIR, load_config
from prebrief.embedder import embed
from prebrief.scanner import get_skill_mtimes, scan_skill_dirs

INDEX_FILE = "prebrief.index"
META_FILE = "prebrief_meta.json"
BUILD_INFO_FILE = "build_info.json"

DIMENSIONS = 384  # bge-small-en-v1.5


def build_index(chunks: list[Chunk]) -> tuple[faiss.IndexFlatIP, list[dict]]:
    """Build a FAISS index from chunks.

    Returns (faiss_index, metadata_list) where metadata_list[i] corresponds
    to the i-th vector in the index.
    """
    if not chunks:
        index = faiss.IndexFlatIP(DIMENSIONS)
        return index, []

    texts = [c.embedding_text for c in chunks]
    vectors = embed(texts)

    index = faiss.IndexFlatIP(DIMENSIONS)
    index.add(vectors)

    metadata = [
        {
            "text": c.text,
            "source": c.source,
            "section": c.section,
            "skill_name": c.skill_name,
            "chunk_type": c.chunk_type,
            "parent_desc": c.parent_desc,
            "tags": c.tags,
        }
        for c in chunks
    ]

    return index, metadata


def save_index(index: faiss.IndexFlatIP, metadata: list[dict], build_time: float) -> None:
    """Persist index, metadata, and build info to ~/.prebrief/index/."""
    INDEX_DIR.mkdir(parents=True, exist_ok=True)

    faiss.write_index(index, str(INDEX_DIR / INDEX_FILE))

    with open(INDEX_DIR / META_FILE, "w") as f:
        json.dump(metadata, f)

    config = load_config()
    skill_dirs = config["sources"]["skills"]

    build_info = {
        "build_time": build_time,
        "chunk_count": index.ntotal,
        "source_mtimes": get_skill_mtimes(skill_dirs),
    }
    with open(INDEX_DIR / BUILD_INFO_FILE, "w") as f:
        json.dump(build_info, f)


def load_index() -> tuple[faiss.IndexFlatIP | None, list[dict]]:
    """Load persisted index and metadata. Returns (None, []) if not found."""
    index_path = INDEX_DIR / INDEX_FILE
    meta_path = INDEX_DIR / META_FILE

    if not index_path.exists() or not meta_path.exists():
        return None, []

    index = faiss.read_index(str(index_path))

    with open(meta_path) as f:
        metadata = json.load(f)

    return index, metadata


def get_build_info() -> dict | None:
    """Load build info (timestamp, chunk count, source mtimes)."""
    info_path = INDEX_DIR / BUILD_INFO_FILE
    if not info_path.exists():
        return None
    with open(info_path) as f:
        return json.load(f)


def check_staleness() -> list[str]:
    """Return list of SKILL.md files that changed since last index build."""
    build_info = get_build_info()
    if not build_info:
        return []

    config = load_config()
    skill_dirs = config["sources"]["skills"]
    current_mtimes = get_skill_mtimes(skill_dirs)
    stored_mtimes = build_info.get("source_mtimes", {})

    changed = []
    # Files modified since build
    for path, mtime in current_mtimes.items():
        if path not in stored_mtimes or mtime > stored_mtimes[path]:
            changed.append(path)
    # Files removed since build
    for path in stored_mtimes:
        if path not in current_mtimes:
            changed.append(path)

    return changed


def rebuild(chunks: list[Chunk] | None = None) -> tuple[int, float]:
    """Full rebuild: scan sources, chunk, embed, save.

    If *chunks* is provided, skip the scan step (caller already did it).
    Returns (chunk_count, elapsed_seconds).
    """
    config = load_config()
    skill_dirs = config["sources"]["skills"]

    start = time.time()
    if chunks is None:
        chunks = scan_skill_dirs(skill_dirs)
    index, metadata = build_index(chunks)
    elapsed = time.time() - start

    save_index(index, metadata, time.time())

    return index.ntotal, elapsed
