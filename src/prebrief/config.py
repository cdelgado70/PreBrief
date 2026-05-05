"""Configuration loading and defaults for PreBrief."""

from __future__ import annotations

import os
from pathlib import Path

import yaml

PREBRIEF_DIR = Path.home() / ".prebrief"
CONFIG_PATH = PREBRIEF_DIR / "config.yaml"
INDEX_DIR = PREBRIEF_DIR / "index"
ANALYTICS_DIR = PREBRIEF_DIR / "analytics"

DEFAULT_CONFIG = {
    "sources": {
        "skills": [
            str(Path.home() / ".claude" / "skills"),
            ".claude/skills",
        ],
        "mindshelf": {
            "url": "http://localhost:8002",
            "enabled": False,
        },
    },
    "thresholds": {
        "high": 0.72,
        "moderate": 0.65,
    },
    "embedding": {
        "model": "BAAI/bge-small-en-v1.5",
        "dimensions": 384,
    },
    "search": {
        "top_k": 10,
        "keyword_boost": 0.1,
        "max_injection_tokens": 800,
    },
    "daemon": {
        "port": 19384,
        "idle_timeout": 0,
        "auto_start": False,
    },
}


def ensure_dirs() -> None:
    """Create PreBrief directories if they don't exist."""
    PREBRIEF_DIR.mkdir(parents=True, exist_ok=True)
    INDEX_DIR.mkdir(parents=True, exist_ok=True)
    ANALYTICS_DIR.mkdir(parents=True, exist_ok=True)


def load_config() -> dict:
    """Load config from ~/.prebrief/config.yaml, creating defaults if missing."""
    ensure_dirs()
    if CONFIG_PATH.exists():
        with open(CONFIG_PATH) as f:
            user_config = yaml.safe_load(f) or {}
        return _merge(DEFAULT_CONFIG, user_config)
    # Write defaults on first run
    with open(CONFIG_PATH, "w") as f:
        yaml.dump(DEFAULT_CONFIG, f, default_flow_style=False, sort_keys=False)
    return dict(DEFAULT_CONFIG)


def _merge(defaults: dict, overrides: dict) -> dict:
    """Deep-merge overrides into defaults."""
    result = dict(defaults)
    for key, value in overrides.items():
        if key in result and isinstance(result[key], dict) and isinstance(value, dict):
            result[key] = _merge(result[key], value)
        else:
            result[key] = value
    return result
