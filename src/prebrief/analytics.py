"""JSONL analytics logging and stats reporting."""

from __future__ import annotations

import json
import time
from collections import Counter
from datetime import datetime, timedelta
from pathlib import Path

from prebrief.config import ANALYTICS_DIR

USAGE_FILE = ANALYTICS_DIR / "usage.jsonl"


def log_search(
    query: str,
    results: list[dict],
    injection_type: str,  # "high" | "moderate" | "none"
    latency_ms: float,
) -> None:
    """Append a search event to the analytics log."""
    ANALYTICS_DIR.mkdir(parents=True, exist_ok=True)

    entry = {
        "timestamp": datetime.now().isoformat(),
        "query": query,
        "results": [
            {
                "skill_name": r.get("skill_name", ""),
                "section": r.get("section", ""),
                "score": r.get("score", 0.0),
                "chunk_type": r.get("chunk_type", ""),
            }
            for r in results
        ],
        "injection_type": injection_type,
        "latency_ms": round(latency_ms, 1),
    }

    with open(USAGE_FILE, "a") as f:
        f.write(json.dumps(entry) + "\n")


def load_events(days: int | None = None) -> list[dict]:
    """Load analytics events, optionally filtered to last N days."""
    if not USAGE_FILE.exists():
        return []

    cutoff = None
    if days is not None:
        cutoff = (datetime.now() - timedelta(days=days)).isoformat()

    events = []
    with open(USAGE_FILE) as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                event = json.loads(line)
                if cutoff and event.get("timestamp", "") < cutoff:
                    continue
                events.append(event)
            except json.JSONDecodeError:
                continue
    return events


def compute_stats(days: int = 7) -> dict:
    """Compute summary statistics from analytics data."""
    events = load_events(days=days)

    total = len(events)
    if total == 0:
        return {"total": 0, "days": days}

    type_counts = Counter(e.get("injection_type", "none") for e in events)

    # Top sources
    source_counts: Counter[str] = Counter()
    for e in events:
        for r in e.get("results", []):
            if r.get("score", 0) >= 0.65:
                source_counts[r["skill_name"]] += 1

    # Score distribution
    all_scores = [
        r["score"]
        for e in events
        for r in e.get("results", [])
        if r.get("score", 0) > 0
    ]

    avg_latency = sum(e.get("latency_ms", 0) for e in events) / total

    return {
        "total": total,
        "days": days,
        "high": type_counts.get("high", 0),
        "moderate": type_counts.get("moderate", 0),
        "none": type_counts.get("none", 0),
        "top_sources": source_counts.most_common(10),
        "avg_latency_ms": round(avg_latency, 1),
        "score_distribution": _histogram(all_scores) if all_scores else {},
    }


def clear_analytics() -> None:
    """Delete the analytics log file."""
    if USAGE_FILE.exists():
        USAGE_FILE.unlink()


def _histogram(scores: list[float], bins: int = 5) -> dict[str, int]:
    """Simple histogram of scores."""
    edges = [i / bins for i in range(bins + 1)]
    hist: dict[str, int] = {}
    for i in range(bins):
        lo, hi = edges[i], edges[i + 1]
        label = f"{lo:.1f}-{hi:.1f}"
        hist[label] = sum(1 for s in scores if lo <= s < hi)
    # Last bin includes upper bound
    label = f"{edges[-2]:.1f}-{edges[-1]:.1f}"
    hist[label] += sum(1 for s in scores if s == edges[-1])
    return hist
