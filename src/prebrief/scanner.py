"""Scan directories for SKILL.md files."""

from __future__ import annotations

from pathlib import Path

from prebrief.chunker import Chunk, chunk_skill


def scan_skill_dirs(directories: list[str]) -> list[Chunk]:
    """Scan a list of directories for */SKILL.md files and chunk them.

    Each directory is expected to contain subdirectories, each with a SKILL.md.
    Also checks for SKILL.md directly in the directory itself.
    """
    all_chunks: list[Chunk] = []
    seen_paths: set[str] = set()

    for dir_str in directories:
        dir_path = Path(dir_str).expanduser().resolve()
        if not dir_path.is_dir():
            continue

        # Find all SKILL.md files (pattern: <dir>/<skill-name>/SKILL.md)
        for skill_file in dir_path.rglob("SKILL.md"):
            real = str(skill_file.resolve())
            if real in seen_paths:
                continue
            seen_paths.add(real)
            try:
                chunks = chunk_skill(skill_file)
                all_chunks.extend(chunks)
            except Exception:
                # Skip files that can't be parsed
                continue

    return all_chunks


def get_skill_mtimes(directories: list[str]) -> dict[str, float]:
    """Return {path: mtime} for all SKILL.md files in the given directories."""
    mtimes: dict[str, float] = {}
    for dir_str in directories:
        dir_path = Path(dir_str).expanduser().resolve()
        if not dir_path.is_dir():
            continue
        for skill_file in dir_path.rglob("SKILL.md"):
            mtimes[str(skill_file.resolve())] = skill_file.stat().st_mtime
    return mtimes
