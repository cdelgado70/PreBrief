"""Tests for analytics logging and stats."""

from unittest.mock import patch

from prebrief.analytics import clear_analytics, compute_stats, load_events, log_search


def test_log_and_load(tmp_path):
    usage_file = tmp_path / "usage.jsonl"
    with (
        patch("prebrief.analytics.USAGE_FILE", usage_file),
        patch("prebrief.analytics.ANALYTICS_DIR", tmp_path),
    ):
        log_search(
            query="deploy to staging",
            results=[{"skill_name": "deploy-staging", "section": "Steps", "score": 0.91, "chunk_type": "skill_section"}],
            injection_type="high",
            latency_ms=12.3,
        )

        events = load_events()
        assert len(events) == 1
        assert events[0]["query"] == "deploy to staging"
        assert events[0]["injection_type"] == "high"
        assert events[0]["latency_ms"] == 12.3


def test_compute_stats(tmp_path):
    usage_file = tmp_path / "usage.jsonl"
    with (
        patch("prebrief.analytics.USAGE_FILE", usage_file),
        patch("prebrief.analytics.ANALYTICS_DIR", tmp_path),
    ):
        for i in range(5):
            log_search("query", [{"skill_name": "s", "section": "x", "score": 0.9, "chunk_type": "skill_section"}], "high", 10.0)
        for i in range(3):
            log_search("query", [{"skill_name": "s", "section": "x", "score": 0.7, "chunk_type": "skill_section"}], "moderate", 10.0)
        for i in range(2):
            log_search("query", [], "none", 5.0)

        stats = compute_stats(days=7)
        assert stats["total"] == 10
        assert stats["high"] == 5
        assert stats["moderate"] == 3
        assert stats["none"] == 2


def test_clear(tmp_path):
    usage_file = tmp_path / "usage.jsonl"
    with (
        patch("prebrief.analytics.USAGE_FILE", usage_file),
        patch("prebrief.analytics.ANALYTICS_DIR", tmp_path),
    ):
        log_search("q", [], "none", 1.0)
        assert usage_file.exists()

        clear_analytics()
        assert not usage_file.exists()


def test_empty_stats(tmp_path):
    usage_file = tmp_path / "usage.jsonl"
    with patch("prebrief.analytics.USAGE_FILE", usage_file):
        stats = compute_stats(days=7)
        assert stats["total"] == 0
