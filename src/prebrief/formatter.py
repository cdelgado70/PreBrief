"""Format search results into injection text using confidence tiers.

High (>=0.72):    Full section content with overconfidence-prevention framing.
Moderate (0.65):  Compressed summary + pointer (max 3, deduplicated by skill).
Low (<0.65):      Nothing injected.
"""

from __future__ import annotations

from prebrief.config import load_config
from prebrief.searcher import SearchResult

MAX_MODERATE_RESULTS = 3


def format_injection(results: list[SearchResult]) -> tuple[str, int]:
    """Format search results into context text for the user prompt.

    Returns (formatted_text, num_injected) where num_injected is the count
    of results that made it into the output after dedup, capping, and budget.
    """
    config = load_config()
    high_threshold = config["thresholds"]["high"]
    moderate_threshold = config["thresholds"]["moderate"]
    max_tokens = config["search"]["max_injection_tokens"]

    high_results = [r for r in results if r.score >= high_threshold]
    moderate_results = [
        r for r in results if moderate_threshold <= r.score < high_threshold
    ]

    # Deduplicate: keep only the best-scoring section per skill
    moderate_results = _dedup_by_skill(moderate_results, exclude_skills={
        r.skill_name for r in high_results
    })

    # Cap moderate results
    moderate_results = moderate_results[:MAX_MODERATE_RESULTS]

    if not high_results and not moderate_results:
        return "", 0

    parts: list[str] = []
    num_injected = 0
    char_budget = max_tokens * 4  # ~4 chars per token estimate

    # High confidence: full procedure, framed as user instruction
    for r in high_results:
        block = (
            f"Use this procedure for {r.skill_name} ({r.section}).\n"
            f"This is specific to this environment — do not substitute with general knowledge.\n\n"
            f"{r.text}"
        )
        if len("\n\n".join(parts + [block])) > char_budget:
            break
        parts.append(block)
        num_injected += 1

    # Moderate confidence: compact pointers, framed as context
    if moderate_results:
        mod_lines = ["Relevant commands for this environment:"]
        for r in moderate_results:
            summary = _summarize(r.text, max_chars=120)
            line = f"- {summary}"
            if len("\n\n".join(parts + ["\n".join(mod_lines + [line])])) > char_budget:
                break
            mod_lines.append(line)
            num_injected += 1
        if len(mod_lines) > 1:
            parts.append("\n".join(mod_lines))

    return "\n\n".join(parts), num_injected


def _dedup_by_skill(
    results: list[SearchResult],
    exclude_skills: set[str] | None = None,
) -> list[SearchResult]:
    """Keep only the highest-scoring result per skill_name.

    Also excludes skills already shown in the high-confidence tier.
    """
    exclude = exclude_skills or set()
    seen: dict[str, SearchResult] = {}
    for r in results:
        if r.skill_name in exclude:
            continue
        if r.skill_name not in seen or r.score > seen[r.skill_name].score:
            seen[r.skill_name] = r
    # Preserve score-descending order
    return sorted(seen.values(), key=lambda r: r.score, reverse=True)


def _source_label(r: SearchResult) -> str:
    """Human-readable source label."""
    if r.chunk_type == "mindshelf_note":
        return "Mindshelf"
    # Extract filename from path
    return r.source.rsplit("/", 1)[-1].rsplit("\\", 1)[-1]


def _summarize(text: str, max_chars: int = 120) -> str:
    """Truncate text to a compact summary."""
    # Collapse whitespace
    text = " ".join(text.split())
    if len(text) <= max_chars:
        return text
    return text[:max_chars].rsplit(" ", 1)[0] + "..."


def _make_pointer(r: SearchResult) -> str:
    """Create a pointer for the agent to fetch full content."""
    if r.chunk_type == "mindshelf_note":
        return f"mindshelf note '{r.skill_name}'"
    return f"/{r.skill_name}"
