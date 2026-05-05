"""Local embedding using bge-small-en-v1.5 via ONNX Runtime.

Downloads the model from HuggingFace Hub on first use, then caches locally.
When the search daemon is running, delegates to it via HTTP for fast responses
(~30ms vs ~4200ms) by avoiding model reload on each invocation.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import numpy as np

MODEL_REPO = "BAAI/bge-small-en-v1.5"
ONNX_FILE = "onnx/model.onnx"
TOKENIZER_FILE = "tokenizer.json"

_session = None  # ort.InferenceSession (lazy-loaded)
_tokenizer = None  # Tokenizer (lazy-loaded)
_skip_daemon = False  # Set True by daemon to prevent self-connection


def _get_cache_dir() -> Path:
    cache = Path(os.environ.get("PREBRIEF_MODEL_CACHE", Path.home() / ".prebrief" / "models"))
    cache.mkdir(parents=True, exist_ok=True)
    return cache


def _ensure_model():
    """Download model if needed, load ONNX session and tokenizer.

    Imports onnxruntime, huggingface_hub, and tokenizers lazily so the
    daemon-path (which only needs urllib) doesn't pay the ~550ms import cost.
    """
    global _session, _tokenizer
    if _session is not None and _tokenizer is not None:
        return _session, _tokenizer

    import onnxruntime as ort
    from huggingface_hub import hf_hub_download
    from tokenizers import Tokenizer

    cache_dir = str(_get_cache_dir())

    model_path = hf_hub_download(
        repo_id=MODEL_REPO,
        filename=ONNX_FILE,
        cache_dir=cache_dir,
    )
    tokenizer_path = hf_hub_download(
        repo_id=MODEL_REPO,
        filename=TOKENIZER_FILE,
        cache_dir=cache_dir,
    )

    sess_options = ort.SessionOptions()
    sess_options.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
    sess_options.intra_op_num_threads = 1
    _session = ort.InferenceSession(model_path, sess_options, providers=["CPUExecutionProvider"])
    _tokenizer = Tokenizer.from_file(tokenizer_path)
    _tokenizer.enable_padding(pad_id=0, pad_token="[PAD]")
    _tokenizer.enable_truncation(max_length=512)

    return _session, _tokenizer


# ── Daemon client (HTTP) ─────────────────────────────────────────────

def _embed_via_daemon(texts: list[str], port: int) -> np.ndarray | None:
    """Try to embed via the daemon's HTTP /embed endpoint. Returns None if unavailable."""
    try:
        from urllib.request import Request, urlopen

        body = json.dumps({"texts": texts}).encode("utf-8")
        req = Request(
            f"http://127.0.0.1:{port}/embed",
            data=body,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        resp = urlopen(req, timeout=5)
        data = json.loads(resp.read())
        if "embeddings" in data:
            return np.array(data["embeddings"], dtype=np.float32)
        return None
    except Exception:
        return None


def _get_daemon_port() -> int | None:
    """Read the daemon port from the PID file."""
    from prebrief.daemon import read_pid_info
    info = read_pid_info()
    return info["port"] if info else None


def _try_auto_start_daemon() -> None:
    """Auto-start the daemon in the background if configured."""
    try:
        from prebrief.config import load_config
        config = load_config()
        daemon_cfg = config.get("daemon", {})
        if not daemon_cfg.get("auto_start", True):
            return

        from prebrief.daemon import start_daemon_background, DEFAULT_PORT, IDLE_TIMEOUT
        port = daemon_cfg.get("port", DEFAULT_PORT)
        idle_timeout = daemon_cfg.get("idle_timeout", IDLE_TIMEOUT)
        start_daemon_background(port=port, idle_timeout=idle_timeout)
    except Exception:
        pass  # Never let auto-start failure break the hook


# ── Public API ───────────────────────────────────────────────────────

def embed(texts: list[str]) -> np.ndarray:
    """Embed a list of texts, returning (N, 384) normalized float32 array.

    Tries the daemon first for fast responses. Falls back to loading the
    model directly if the daemon is unavailable (and auto-starts it for
    next time).
    """
    if not _skip_daemon:
        port = _get_daemon_port()
        if port is not None:
            result = _embed_via_daemon(texts, port)
            if result is not None:
                return result

        # Daemon unavailable — auto-start for next invocation
        _try_auto_start_daemon()

    session, tokenizer = _ensure_model()
    return _embed_batched(texts, session, tokenizer)


# Maximum texts per ONNX inference call to avoid OOM on large indices
_BATCH_SIZE = 32


def _embed_batched(texts: list[str], session, tokenizer) -> np.ndarray:
    """Embed texts in fixed-size batches to avoid OOM on large inputs."""
    all_normalized: list[np.ndarray] = []
    for i in range(0, len(texts), _BATCH_SIZE):
        batch = texts[i : i + _BATCH_SIZE]
        all_normalized.append(_embed_batch(batch, session, tokenizer))
    return np.concatenate(all_normalized, axis=0)


def _embed_batch(texts: list[str], session, tokenizer) -> np.ndarray:
    """Embed a single batch of texts, returning (N, 384) normalized float32."""
    encodings = tokenizer.encode_batch(texts)
    input_ids = np.array([e.ids for e in encodings], dtype=np.int64)
    attention_mask = np.array([e.attention_mask for e in encodings], dtype=np.int64)
    token_type_ids = np.zeros_like(input_ids, dtype=np.int64)

    outputs = session.run(
        None,
        {
            "input_ids": input_ids,
            "attention_mask": attention_mask,
            "token_type_ids": token_type_ids,
        },
    )

    # Mean pooling over token embeddings, masked by attention
    token_embeddings = outputs[0]  # (batch, seq_len, hidden_dim)
    mask_expanded = attention_mask[:, :, np.newaxis].astype(np.float32)
    summed = (token_embeddings * mask_expanded).sum(axis=1)
    counts = mask_expanded.sum(axis=1).clip(min=1e-9)
    pooled = summed / counts

    # L2 normalize
    norms = np.linalg.norm(pooled, axis=1, keepdims=True).clip(min=1e-9)
    normalized = (pooled / norms).astype(np.float32)

    return normalized


def embed_single(text: str) -> np.ndarray:
    """Embed a single text, returning (384,) normalized float32 array."""
    return embed([text])[0]
