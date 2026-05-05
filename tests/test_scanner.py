"""Tests for the SKILL.md scanner."""

from pathlib import Path

from prebrief.scanner import get_skill_mtimes, scan_skill_dirs

FIXTURES = Path(__file__).parent / "fixtures"


def test_scan_finds_skills():
    chunks = scan_skill_dirs([str(FIXTURES)])
    skill_names = {c.skill_name for c in chunks}
    assert "deploy-staging" in skill_names
    assert "gws-gmail" in skill_names


def test_scan_chunk_count():
    chunks = scan_skill_dirs([str(FIXTURES)])
    # deploy-staging: 3 chunks, gws-gmail: 4 chunks = 7 total
    assert len(chunks) == 7


def test_scan_nonexistent_dir():
    chunks = scan_skill_dirs(["/nonexistent/path"])
    assert chunks == []


def test_get_mtimes():
    mtimes = get_skill_mtimes([str(FIXTURES)])
    assert len(mtimes) == 2
    for path, mtime in mtimes.items():
        assert "SKILL.md" in path
        assert mtime > 0
