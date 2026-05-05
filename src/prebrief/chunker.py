"""Section-based chunking of SKILL.md files.

Splits SKILL.md at ## headings. Each section becomes one FAISS vector.
Embedding input prepends context (skill name + section name) for better matching.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class Chunk:
    """A single indexed chunk from a knowledge source."""

    text: str  # The section content (markdown body)
    embedding_text: str  # Text sent to the embedding model (with prepended context)
    source: str  # File path or source identifier
    section: str  # Section heading (e.g. "Attachments")
    skill_name: str  # Skill name from frontmatter or directory
    chunk_type: str = "skill_section"  # skill_section | mindshelf_note
    parent_desc: str = ""  # Skill description from frontmatter
    tags: list[str] = field(default_factory=list)


def parse_frontmatter(content: str) -> tuple[dict, str]:
    """Extract YAML frontmatter and return (metadata, body).

    Handles the --- delimited frontmatter at the top of SKILL.md files.
    """
    match = re.match(r"^---\s*\n(.*?)\n---\s*\n", content, re.DOTALL)
    if not match:
        return {}, content

    fm_text = match.group(1)
    metadata = {}
    for line in fm_text.splitlines():
        if ":" in line:
            key, _, value = line.partition(":")
            metadata[key.strip()] = value.strip().strip("\"'")
    return metadata, content[match.end() :]


def chunk_skill(path: Path) -> list[Chunk]:
    """Split a SKILL.md file into section-based chunks.

    Each ## heading starts a new chunk. If a section exceeds ~500 tokens
    (~2000 chars), it's further split at ### sub-headings.
    """
    content = path.read_text(encoding="utf-8")
    metadata, body = parse_frontmatter(content)

    skill_name = metadata.get("name", path.parent.name)
    description = metadata.get("description", "")

    sections = _split_at_headings(body, level=2)

    chunks = []
    for heading, section_body in sections:
        section_text = section_body.strip()
        if not section_text:
            continue

        # If section is too long, split at ### sub-headings
        if len(section_text) > 2000:
            sub_sections = _split_at_headings(
                f"## {heading}\n{section_text}", level=3
            )
            for sub_heading, sub_body in sub_sections:
                sub_body = sub_body.strip()
                if not sub_body:
                    continue
                full_heading = (
                    f"{heading} > {sub_heading}" if sub_heading != heading else heading
                )
                chunks.append(
                    _make_chunk(
                        path, skill_name, description, full_heading, sub_body
                    )
                )
        else:
            chunks.append(
                _make_chunk(path, skill_name, description, heading, section_text)
            )

    # If no ## headings found, treat the whole body as one chunk
    if not chunks and body.strip():
        chunks.append(
            _make_chunk(path, skill_name, description, "Overview", body.strip())
        )

    return chunks


def _split_at_headings(text: str, level: int) -> list[tuple[str, str]]:
    """Split text at markdown headings of the given level.

    Returns list of (heading_text, body_under_heading).
    Content before the first heading is assigned heading "Overview".
    """
    prefix = "#" * level
    pattern = re.compile(rf"^{prefix}\s+(.+)$", re.MULTILINE)

    matches = list(pattern.finditer(text))
    if not matches:
        return [("Overview", text)]

    sections = []

    # Content before first heading
    before = text[: matches[0].start()].strip()
    if before:
        sections.append(("Overview", before))

    for i, match in enumerate(matches):
        heading = match.group(1).strip()
        start = match.end()
        end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
        body = text[start:end].strip()
        sections.append((heading, body))

    return sections


def _make_chunk(
    path: Path,
    skill_name: str,
    description: str,
    section: str,
    text: str,
) -> Chunk:
    """Create a Chunk with prepended context for embedding."""
    # Build embedding text: skill name + section name + content
    context_parts = [skill_name]
    if section and section != "Overview":
        context_parts.append(section)
    if description:
        context_parts.append(f"({description})")

    embedding_text = f"{' - '.join(context_parts)}: {text}"

    return Chunk(
        text=text,
        embedding_text=embedding_text,
        source=str(path),
        section=section,
        skill_name=skill_name,
        chunk_type="skill_section",
        parent_desc=description,
    )
