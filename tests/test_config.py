"""Tests for config loading."""

import tempfile
from pathlib import Path
from unittest.mock import patch

import yaml

from prebrief.config import DEFAULT_CONFIG, _merge, load_config


def test_merge_deep():
    defaults = {"a": {"b": 1, "c": 2}, "d": 3}
    overrides = {"a": {"b": 99}, "e": 4}
    result = _merge(defaults, overrides)
    assert result == {"a": {"b": 99, "c": 2}, "d": 3, "e": 4}


def test_merge_replace_non_dict():
    defaults = {"a": [1, 2, 3]}
    overrides = {"a": [4, 5]}
    result = _merge(defaults, overrides)
    assert result == {"a": [4, 5]}


def test_load_config_creates_default(tmp_path):
    config_path = tmp_path / "config.yaml"
    with (
        patch("prebrief.config.CONFIG_PATH", config_path),
        patch("prebrief.config.PREBRIEF_DIR", tmp_path),
        patch("prebrief.config.INDEX_DIR", tmp_path / "index"),
        patch("prebrief.config.ANALYTICS_DIR", tmp_path / "analytics"),
    ):
        config = load_config()

    assert config["thresholds"]["high"] == 0.72
    assert config["thresholds"]["moderate"] == 0.65
    assert config_path.exists()


def test_load_config_merges_overrides(tmp_path):
    config_path = tmp_path / "config.yaml"
    with open(config_path, "w") as f:
        yaml.dump({"thresholds": {"high": 0.90}}, f)

    with (
        patch("prebrief.config.CONFIG_PATH", config_path),
        patch("prebrief.config.PREBRIEF_DIR", tmp_path),
        patch("prebrief.config.INDEX_DIR", tmp_path / "index"),
        patch("prebrief.config.ANALYTICS_DIR", tmp_path / "analytics"),
    ):
        config = load_config()

    assert config["thresholds"]["high"] == 0.90
    assert config["thresholds"]["moderate"] == 0.65  # default preserved
