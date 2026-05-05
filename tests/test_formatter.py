"""Tests for injection formatting."""

from prebrief.formatter import _source_label, format_injection
from prebrief.searcher import SearchResult


def _make_result(score=0.90, skill_name="deploy-staging", section="Steps", text="Step 1: do stuff"):
    return SearchResult(
        score=score,
        text=text,
        source="/path/to/SKILL.md",
        section=section,
        skill_name=skill_name,
        chunk_type="skill_section",
        parent_desc="Deploy stuff",
    )


def test_high_confidence_injection():
    results = [_make_result(score=0.91)]
    injection, count = format_injection(results)
    assert "Use this procedure for deploy-staging" in injection
    assert "do not substitute with general knowledge" in injection
    assert "Step 1: do stuff" in injection
    assert count == 1


def test_moderate_confidence_injection():
    results = [_make_result(score=0.70)]
    injection, count = format_injection(results)
    assert "Possibly relevant procedures" in injection
    assert "ask the user before acting" in injection
    assert "## deploy-staging — Steps" in injection
    assert "Step 1: do stuff" in injection
    assert count == 1


def test_moderate_full_content_not_truncated():
    long_text = "Step 1: " + "x" * 500  # >> 120 chars (the old truncation cap)
    results = [_make_result(score=0.70, text=long_text)]
    injection, count = format_injection(results)
    assert long_text in injection
    assert count == 1


def test_low_confidence_no_injection():
    results = [_make_result(score=0.50)]
    injection, count = format_injection(results)
    assert injection == ""
    assert count == 0


def test_mixed_tiers():
    results = [
        _make_result(score=0.92, section="Steps"),
        _make_result(score=0.65, section="Troubleshooting", skill_name="deploy-troubleshoot"),
    ]
    injection, count = format_injection(results)
    assert "Use this procedure for deploy-staging" in injection
    assert "Possibly relevant procedures" in injection
    assert "## deploy-troubleshoot — Troubleshooting" in injection
    assert count == 2


def test_source_label_mindshelf():
    r = _make_result()
    r.chunk_type = "mindshelf_note"
    assert _source_label(r) == "Mindshelf"
