"""Integration tests that require the embedding model.

These tests download bge-small-en-v1.5 on first run (~130MB).
"""

import json
from pathlib import Path
from unittest.mock import patch

import pytest

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture(scope="module")
def built_index(tmp_path_factory):
    """Build an index from test fixtures."""
    tmp = tmp_path_factory.mktemp("prebrief")
    index_dir = tmp / "index"
    analytics_dir = tmp / "analytics"
    config_path = tmp / "config.yaml"

    import yaml

    config = {
        "sources": {
            "skills": [str(FIXTURES)],
            "mindshelf": {"enabled": False},
        },
        "thresholds": {"high": 0.85, "moderate": 0.65},
        "embedding": {"model": "BAAI/bge-small-en-v1.5", "dimensions": 384},
        "search": {"top_k": 10, "keyword_boost": 0.1, "max_injection_tokens": 800},
    }
    with open(config_path, "w") as f:
        yaml.dump(config, f)

    with (
        patch("prebrief.config.CONFIG_PATH", config_path),
        patch("prebrief.config.PREBRIEF_DIR", tmp),
        patch("prebrief.config.INDEX_DIR", index_dir),
        patch("prebrief.config.ANALYTICS_DIR", analytics_dir),
        patch("prebrief.indexer.INDEX_DIR", index_dir),
        patch("prebrief.analytics.ANALYTICS_DIR", analytics_dir),
        patch("prebrief.analytics.USAGE_FILE", analytics_dir / "usage.jsonl"),
    ):
        index_dir.mkdir(parents=True, exist_ok=True)
        analytics_dir.mkdir(parents=True, exist_ok=True)

        from prebrief.indexer import rebuild
        count, elapsed = rebuild()
        assert count == 7  # 3 deploy + 4 gmail

        yield {
            "tmp": tmp,
            "index_dir": index_dir,
            "analytics_dir": analytics_dir,
            "config_path": config_path,
        }


def _patches(ctx):
    """Return context managers for all path patches."""
    from contextlib import ExitStack
    stack = ExitStack()
    stack.enter_context(patch("prebrief.config.CONFIG_PATH", ctx["config_path"]))
    stack.enter_context(patch("prebrief.config.PREBRIEF_DIR", ctx["tmp"]))
    stack.enter_context(patch("prebrief.config.INDEX_DIR", ctx["index_dir"]))
    stack.enter_context(patch("prebrief.config.ANALYTICS_DIR", ctx["analytics_dir"]))
    stack.enter_context(patch("prebrief.indexer.INDEX_DIR", ctx["index_dir"]))
    stack.enter_context(patch("prebrief.analytics.ANALYTICS_DIR", ctx["analytics_dir"]))
    stack.enter_context(patch("prebrief.analytics.USAGE_FILE", ctx["analytics_dir"] / "usage.jsonl"))
    return stack


def test_search_deploy(built_index):
    with _patches(built_index):
        from prebrief.searcher import search
        results = search("deploy the new version to staging")
        assert len(results) > 0
        # deploy-staging should be the top result
        assert results[0].skill_name == "deploy-staging"
        assert results[0].score > 0.5


def test_search_gmail(built_index):
    with _patches(built_index):
        from prebrief.searcher import search
        results = search("download the PDF Sarah sent me in Gmail")
        assert len(results) > 0
        # gws-gmail should be among top results
        gmail_results = [r for r in results if r.skill_name == "gws-gmail"]
        assert len(gmail_results) > 0


def test_search_no_match(built_index):
    with _patches(built_index):
        from prebrief.searcher import search
        results = search("quantum physics simulation")
        # Should still return results but with low scores
        if results:
            assert results[0].score < 0.85


def test_format_high_confidence(built_index):
    with _patches(built_index):
        from prebrief.formatter import format_injection
        from prebrief.searcher import search
        results = search("deploy the application to staging environment using kustomize")
        injection, count = format_injection(results)
        # With a very specific query, should get a high-confidence match
        if results and results[0].score >= 0.85:
            assert "Use this procedure for" in injection
            assert "do not substitute" in injection
            assert count >= 1
