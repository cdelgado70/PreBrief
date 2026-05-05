"""Tests for the PreBrief search daemon (HTTP API)."""

from __future__ import annotations

import json
import threading
import time
from urllib.error import URLError
from urllib.request import Request, urlopen

import numpy as np
import pytest

from prebrief.daemon import (
    DEFAULT_PORT,
    PID_FILE,
    SearchDaemon,
    _is_process_alive,
    ping_daemon,
    read_pid_info,
    stop_daemon,
)


# ── Helpers ──────────────────────────────────────────────────────────

def _find_free_port() -> int:
    import socket
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def _wait_for_port(port: int, timeout: float = 5.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            resp = urlopen(f"http://127.0.0.1:{port}/ping", timeout=1)
            data = json.loads(resp.read())
            if data.get("status") == "ok":
                return True
        except Exception:
            time.sleep(0.1)
    return False


def _http_post(port: int, path: str, body: dict, timeout: float = 5.0) -> dict:
    """Send an HTTP POST and return the parsed JSON response."""
    data = json.dumps(body).encode("utf-8")
    req = Request(
        f"http://127.0.0.1:{port}{path}",
        data=data,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    resp = urlopen(req, timeout=timeout)
    return json.loads(resp.read())


def _http_get(port: int, path: str, timeout: float = 5.0) -> dict:
    """Send an HTTP GET and return the parsed JSON response."""
    resp = urlopen(f"http://127.0.0.1:{port}{path}", timeout=timeout)
    return json.loads(resp.read())


# ── Fake daemon for testing without real ONNX model ──────────────────

class FakeDaemon(SearchDaemon):
    """Daemon subclass with a mock model for fast testing."""

    def _load_model(self):
        self._session = "fake_session"
        self._tokenizer = "fake_tokenizer"

    def _embed(self, texts):
        return [[float(i) / 384 for i in range(384)] for _ in texts]

    def _setup_search_pipeline(self):
        pass  # Skip patching real modules in tests

    def _handle_search(self, body):
        """Simplified search for testing — returns based on prompt content."""
        prompt = body.get("prompt", "").strip()
        empty_meta = {"prompt": prompt, "injection_type": "none", "top_score": 0, "num_results": 0, "injection_len": 0, "is_stale": False}
        if not prompt or len(prompt) < 3:
            return {"context": ""}, empty_meta
        if "deploy" in prompt.lower():
            ctx = f"Use this procedure for deploy-staging: {prompt}"
            meta = {"prompt": prompt, "injection_type": "high", "top_score": 0.85, "num_results": 1, "injection_len": len(ctx), "is_stale": False}
            return {"context": ctx}, meta
        return {"context": ""}, empty_meta


@pytest.fixture
def daemon_port():
    """Start a FakeDaemon in a background thread and return its port."""
    port = _find_free_port()
    daemon = FakeDaemon(port=port, idle_timeout=30)
    thread = threading.Thread(target=daemon.run, daemon=True)
    thread.start()
    assert _wait_for_port(port), f"Daemon did not start on port {port}"
    yield port
    # Stop daemon
    try:
        _http_post(port, "/stop", {})
    except Exception:
        pass
    thread.join(timeout=5)


# ── Ping / health check ─────────────────────────────────────────────

def test_ping(daemon_port):
    resp = _http_get(daemon_port, "/ping")
    assert resp["status"] == "ok"


def test_ping_helper(daemon_port):
    assert ping_daemon(daemon_port) is True


def test_ping_no_server():
    port = _find_free_port()
    assert ping_daemon(port) is False


# ── Embed endpoint ───────────────────────────────────────────────────

def test_embed(daemon_port):
    resp = _http_post(daemon_port, "/embed", {"texts": ["hello world"]})
    assert "embeddings" in resp
    assert len(resp["embeddings"]) == 1
    assert len(resp["embeddings"][0]) == 384


def test_embed_batch(daemon_port):
    resp = _http_post(daemon_port, "/embed", {"texts": ["one", "two", "three"]})
    assert len(resp["embeddings"]) == 3


def test_embed_empty_texts(daemon_port):
    req = Request(
        f"http://127.0.0.1:{daemon_port}/embed",
        data=json.dumps({"texts": []}).encode(),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        resp = urlopen(req, timeout=5)
        data = json.loads(resp.read())
        assert "error" in data
    except Exception as e:
        # 400 status raises URLError — that's correct behavior
        assert "400" in str(e)


# ── Search endpoint ──────────────────────────────────────────────────

def test_search_match(daemon_port):
    resp = _http_post(daemon_port, "/search", {"prompt": "deploy to staging"})
    assert "context" in resp
    assert "deploy" in resp["context"]


def test_search_no_match(daemon_port):
    resp = _http_post(daemon_port, "/search", {"prompt": "fix the login bug"})
    assert resp["context"] == ""


def test_search_empty_prompt(daemon_port):
    resp = _http_post(daemon_port, "/search", {"prompt": ""})
    assert resp["context"] == ""


def test_search_short_prompt(daemon_port):
    resp = _http_post(daemon_port, "/search", {"prompt": "hi"})
    assert resp["context"] == ""


# ── Stop endpoint ────────────────────────────────────────────────────

def test_stop(daemon_port):
    resp = _http_post(daemon_port, "/stop", {})
    assert resp["status"] == "stopping"
    time.sleep(2)
    assert ping_daemon(daemon_port) is False


# ── 404 handling ─────────────────────────────────────────────────────

def test_unknown_path(daemon_port):
    req = Request(
        f"http://127.0.0.1:{daemon_port}/bogus",
        data=b"{}",
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        urlopen(req, timeout=5)
        pytest.fail("Should have returned 404")
    except Exception as e:
        assert "404" in str(e)


# ── Concurrent requests ─────────────────────────────────────────────

def test_concurrent_requests(daemon_port):
    results = [None] * 5

    def query(idx):
        results[idx] = _http_post(daemon_port, "/embed", {"texts": [f"query {idx}"]})

    threads = [threading.Thread(target=query, args=(i,)) for i in range(5)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=10)

    for r in results:
        assert r is not None
        assert "embeddings" in r


# ── PID file management ─────────────────────────────────────────────

def test_read_pid_info_no_file(tmp_path):
    from unittest.mock import patch
    with patch("prebrief.daemon.PID_FILE", tmp_path / "nonexistent.pid"):
        assert read_pid_info() is None


def test_read_pid_info_stale_pid(tmp_path):
    from unittest.mock import patch
    pid_file = tmp_path / "daemon.pid"
    pid_file.write_text(json.dumps({"pid": 999999999, "port": 19384}))
    with patch("prebrief.daemon.PID_FILE", pid_file):
        assert read_pid_info() is None
    assert not pid_file.exists()


def test_is_process_alive_current():
    import os
    assert _is_process_alive(os.getpid()) is True


def test_is_process_alive_nonexistent():
    assert _is_process_alive(999999999) is False


# ── Embedder HTTP client ────────────────────────────────────────────

def test_embed_via_daemon(daemon_port):
    from prebrief.embedder import _embed_via_daemon
    result = _embed_via_daemon(["test query"], daemon_port)
    assert result is not None
    assert isinstance(result, np.ndarray)
    assert result.shape == (1, 384)


def test_embed_via_daemon_no_server():
    from prebrief.embedder import _embed_via_daemon
    port = _find_free_port()
    result = _embed_via_daemon(["test"], port)
    assert result is None


# ── Idle timeout ─────────────────────────────────────────────────────

def test_idle_timeout():
    port = _find_free_port()
    daemon = FakeDaemon(port=port, idle_timeout=2)
    thread = threading.Thread(target=daemon.run, daemon=True)
    thread.start()
    assert _wait_for_port(port)
    assert ping_daemon(port) is True

    # Wait for idle timeout (2s) + poll interval (1s) + buffer
    time.sleep(5)
    assert ping_daemon(port) is False
    thread.join(timeout=2)
