"""Tests for injection formatting."""

from unittest.mock import patch

from prebrief.formatter import _make_pointer, _source_label, _summarize, format_injection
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
    assert "Relevant commands for this environment:" in injection
    assert "Step 1: do stuff" in injection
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
    assert "Relevant commands for this environment:" in injection
    assert count == 2


def test_summarize():
    short = "Hello world"
    assert _summarize(short) == "Hello world"

    long = "word " * 100
    result = _summarize(long, max_chars=50)
    assert len(result) <= 54  # 50 + "..."
    assert result.endswith("...")


def test_source_label_mindshelf():
    r = _make_result()
    r.chunk_type = "mindshelf_note"
    assert _source_label(r) == "Mindshelf"


def test_make_pointer_skill():
    r = _make_result()
    assert _make_pointer(r) == "/deploy-staging"


def test_make_pointer_mindshelf():
    r = _make_result()
    r.chunk_type = "mindshelf_note"
    assert "mindshelf note" in _make_pointer(r)
