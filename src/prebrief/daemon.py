"""PreBrief search daemon: HTTP server that keeps the ONNX model and FAISS
index loaded in memory, serving search and embedding requests.

Eliminates Python startup (~150ms), model load (~4s), and index load (~50ms)
on every request. The VSCode extension calls this daemon via HTTP.

HTTP API (127.0.0.1, default port 19384):
  POST /search  — full pipeline: embed → FAISS → Mindshelf → format
                   Request:  {"prompt": "deploy to staging"}
                   Response: {"context": "..."}  (empty string if no match)
  POST /embed   — embedding only
                   Request:  {"texts": ["query"]}
                   Response: {"embeddings": [[...384 floats...]]}
  GET  /ping    — health check → {"status": "ok"}
  POST /stop    — graceful shutdown → {"status": "stopping"}
"""

from __future__ import annotations

import json
import os
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

PID_FILE = Path.home() / ".prebrief" / "daemon.pid"
DEFAULT_PORT = 19384
IDLE_TIMEOUT = 0  # seconds (0 = no timeout, runs until stopped)


# ── HTTP request handler ─────────────────────────────────────────────

class _Handler(BaseHTTPRequestHandler):
    """HTTP handler that dispatches to the SearchDaemon instance."""

    daemon: SearchDaemon = None  # Set before server starts

    def log_message(self, format, *args):
        pass  # Suppress default logging; we do our own

    def _read_body(self) -> dict:
        length = int(self.headers.get("Content-Length", 0))
        if length > 0:
            return json.loads(self.rfile.read(length))
        return {}

    def _respond(self, code: int, obj: dict) -> None:
        body = json.dumps(obj).encode("utf-8")
        try:
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        except (ConnectionResetError, BrokenPipeError, OSError):
            pass  # Client disconnected (hook timeout) — nothing to do

    def do_GET(self):
        if self.path == "/ping":
            self.daemon._last_activity = time.monotonic()
            self._respond(200, {"status": "ok"})
            self.daemon._log("ping")
        else:
            self._respond(404, {"error": "not found"})

    def do_POST(self):
        if self.path == "/search":
            body = self._read_body()
            self.daemon._last_activity = time.monotonic()
            t0 = time.monotonic()
            result, meta = self.daemon._handle_search(body)
            elapsed = (time.monotonic() - t0) * 1000
            self._respond(200, result)
            preview = meta["prompt"][:60] if meta["prompt"] else "(empty)"
            itype = meta["injection_type"]
            if itype.startswith("skip:"):
                log_msg = f'"{preview}" → skip ({itype[5:]})'
            elif itype == "none":
                log_msg = f'"{preview}" → skip'
            else:
                log_msg = f'"{preview}" → {itype.upper()} ({meta["top_score"]:.2f}) {meta["num_results"]} matches, {meta["num_injected"]} injected, {meta["injection_len"]} chars'
            if meta["is_stale"]:
                log_msg += " ⚠ INDEX STALE"
            self.daemon._log(log_msg)

        elif self.path == "/embed":
            body = self._read_body()
            self.daemon._last_activity = time.monotonic()
            texts = body.get("texts", [])
            if not texts:
                self._respond(400, {"error": "no texts provided"})
                self.daemon._log("embed (empty) → error")
            else:
                t0 = time.monotonic()
                embeddings = self.daemon._embed(texts)
                elapsed = (time.monotonic() - t0) * 1000
                self._respond(200, {"embeddings": embeddings})
                preview = texts[0][:60] + ("..." if len(texts[0]) > 60 else "")
                n = len(texts)
                batch = f" ({n} texts)" if n > 1 else ""
                self.daemon._log(f'embed "{preview}"{batch} → 384d in {elapsed:.0f}ms')

        elif self.path == "/stop":
            self.daemon._last_activity = time.monotonic()
            self._respond(200, {"status": "stopping"})
            self.daemon._running = False
            self.daemon._log("stop")

        else:
            self._respond(404, {"error": "not found"})


# ── Search daemon ────────────────────────────────────────────────────

class SearchDaemon:
    """HTTP server that loads the ONNX model and FAISS index once, then
    serves full search-pipeline requests and embedding requests."""

    def __init__(self, port: int = DEFAULT_PORT, idle_timeout: int = IDLE_TIMEOUT):
        self.port = port
        self.idle_timeout = idle_timeout
        self._last_activity = time.monotonic()
        self._running = False
        self._session = None
        self._tokenizer = None
        self._faiss_index = None
        self._metadata: list[dict] = []
        self._build_mtime: float | None = None
        self._config: dict = {}
        self._rebuilding = False

    def _log(self, msg: str) -> None:
        """Log a timestamped message to stderr."""
        ts = time.strftime("%H:%M:%S")
        print(f"[{ts}] {msg}", file=sys.stderr, flush=True)

    # ── Model loading ────────────────────────────────────────────────

    def _load_model(self) -> None:
        """Load the ONNX model and tokenizer (the expensive operation)."""
        import numpy as np
        import onnxruntime as ort
        from huggingface_hub import hf_hub_download
        from tokenizers import Tokenizer

        from prebrief.embedder import MODEL_REPO, ONNX_FILE, TOKENIZER_FILE, _get_cache_dir

        cache_dir = str(_get_cache_dir())
        model_path = hf_hub_download(repo_id=MODEL_REPO, filename=ONNX_FILE, cache_dir=cache_dir)
        tokenizer_path = hf_hub_download(repo_id=MODEL_REPO, filename=TOKENIZER_FILE, cache_dir=cache_dir)

        sess_options = ort.SessionOptions()
        sess_options.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
        sess_options.intra_op_num_threads = 1
        self._session = ort.InferenceSession(model_path, sess_options, providers=["CPUExecutionProvider"])

        self._tokenizer = Tokenizer.from_file(tokenizer_path)
        self._tokenizer.enable_padding(pad_id=0, pad_token="[PAD]")
        self._tokenizer.enable_truncation(max_length=512)

    def _embed(self, texts: list[str]) -> list[list[float]]:
        """Run inference and return normalized embeddings."""
        from prebrief.embedder import _embed_batched

        result = _embed_batched(texts, self._session, self._tokenizer)
        return result.tolist()

    # ── Index management ─────────────────────────────────────────────

    def _load_index(self) -> None:
        """Load FAISS index and metadata into memory."""
        from prebrief.config import INDEX_DIR

        index_path = INDEX_DIR / "prebrief.index"
        meta_path = INDEX_DIR / "prebrief_meta.json"
        build_info_path = INDEX_DIR / "build_info.json"

        if not index_path.exists() or not meta_path.exists():
            self._faiss_index = None
            self._metadata = []
            self._build_mtime = None
            return

        import faiss

        self._faiss_index = faiss.read_index(str(index_path))
        with open(meta_path) as f:
            self._metadata = json.load(f)

        if build_info_path.exists():
            self._build_mtime = build_info_path.stat().st_mtime

    def _check_index(self) -> None:
        """Reload index if build_info.json changed (e.g. after rebuild-index)."""
        from prebrief.config import INDEX_DIR

        build_info_path = INDEX_DIR / "build_info.json"
        if not build_info_path.exists():
            return

        try:
            current_mtime = build_info_path.stat().st_mtime
        except OSError:
            return

        if self._build_mtime is None or current_mtime != self._build_mtime:
            self._log("Index changed, reloading")
            self._load_index()

    def _trigger_rebuild(self, num_stale: int) -> None:
        """Rebuild the index in a background thread, then reload it."""
        self._rebuilding = True
        self._log(f"⚠ Index stale ({num_stale} file(s) changed) — rebuilding in background")

        def rebuild_worker():
            try:
                from prebrief.indexer import rebuild
                count, elapsed = rebuild()
                self._load_index()
                # Re-patch indexer to use the new cached index
                import prebrief.indexer as _indexer
                _indexer.load_index = lambda: (self._faiss_index, self._metadata)
                self._log(f"✓ Index rebuilt: {count} chunks in {elapsed:.1f}s")
            except Exception as e:
                self._log(f"✗ Index rebuild failed: {e}")
            finally:
                self._rebuilding = False

        t = threading.Thread(target=rebuild_worker, daemon=True)
        t.start()

    # ── Search pipeline ──────────────────────────────────────────────

    def _setup_search_pipeline(self) -> None:
        """Configure embedder and indexer modules to use daemon's cached state.

        This patches module-level state so that searcher.search() transparently
        uses the daemon's ONNX session and FAISS index instead of loading them
        from disk on every call.
        """
        import prebrief.embedder as _embedder
        import prebrief.indexer as _indexer

        # Tell embedder to skip daemon client (prevents self-connection loop)
        _embedder._skip_daemon = True
        # Inject our pre-loaded session so _ensure_model() returns immediately
        _embedder._session = self._session
        _embedder._tokenizer = self._tokenizer

        # Patch load_index to return our cached index
        self._orig_load_index = _indexer.load_index
        _indexer.load_index = lambda: (self._faiss_index, self._metadata)

    def _handle_search(self, body: dict) -> tuple[dict, dict]:
        """Full search pipeline: embed → FAISS → Mindshelf → format.

        Returns (response_dict, search_meta) where search_meta contains:
          prompt, injection_type, top_score, num_results, injection_len, is_stale
        """
        start = time.time()

        from prebrief.analytics import log_search
        from prebrief.formatter import format_injection
        from prebrief.indexer import check_staleness
        from prebrief.mindshelf import search_mindshelf
        from prebrief.searcher import search

        prompt = body.get("prompt", "").strip()
        empty_meta = {"prompt": prompt, "injection_type": "none", "top_score": 0, "num_results": 0, "injection_len": 0, "is_stale": False}
        if not prompt or len(prompt) < 3:
            return {"context": ""}, empty_meta

        # Reload index if rebuild-index ran since last check
        self._check_index()

        # Update the patched load_index with latest cached state
        import prebrief.indexer as _indexer
        _indexer.load_index = lambda: (self._faiss_index, self._metadata)

        if self._faiss_index is None or self._faiss_index.ntotal == 0:
            return {"context": ""}, empty_meta

        # FAISS search (uses patched embedder + indexer)
        faiss_results = search(prompt)

        # Mindshelf
        ms_results = search_mindshelf(prompt)

        # Merge results by score
        all_results = faiss_results + ms_results
        all_results.sort(key=lambda r: r.score, reverse=True)
        top_k = self._config["search"]["top_k"]
        all_results = all_results[:top_k]

        # Format injection text
        injection, num_injected = format_injection(all_results)

        # Auto-rebuild stale index in background
        stale_files = check_staleness()
        is_stale = bool(stale_files)
        if stale_files and not self._rebuilding:
            self._trigger_rebuild(len(stale_files))
            stale_note = (
                "\n\nNote: The search index is being rebuilt in the background "
                f"({len(stale_files)} file(s) changed since last build). "
                "Results may not include recent changes. "
                "Updated results will be available on your next prompt."
            )
            injection = injection + stale_note if injection else stale_note

        elapsed_ms = (time.time() - start) * 1000

        # Determine injection type
        high_threshold = self._config["thresholds"]["high"]
        moderate_threshold = self._config["thresholds"]["moderate"]
        if all_results and all_results[0].score >= high_threshold:
            injection_type = "high"
        elif all_results and all_results[0].score >= moderate_threshold:
            injection_type = "moderate"
        else:
            injection_type = "none"

        top_score = all_results[0].score if all_results else 0
        injection_len = len(injection) if injection else 0

        # Analytics
        log_search(
            query=prompt,
            results=[
                {"skill_name": r.skill_name, "section": r.section, "score": r.score, "chunk_type": r.chunk_type}
                for r in all_results
            ],
            injection_type=injection_type,
            latency_ms=elapsed_ms,
        )

        meta = {
            "prompt": prompt,
            "injection_type": injection_type,
            "top_score": top_score,
            "num_results": len(all_results),
            "num_injected": num_injected,
            "injection_len": injection_len,
            "is_stale": is_stale,
        }

        return {"context": injection or ""}, meta

    # ── Server lifecycle ─────────────────────────────────────────────

    def _write_pid(self) -> None:
        PID_FILE.parent.mkdir(parents=True, exist_ok=True)
        PID_FILE.write_text(json.dumps({"pid": os.getpid(), "port": self.port}))

    def _remove_pid(self) -> None:
        try:
            PID_FILE.unlink(missing_ok=True)
        except Exception:
            pass

    def run(self) -> None:
        """Start the daemon: load model + index, serve HTTP, auto-exit on idle."""
        # Abort early if another daemon already owns this port
        if ping_daemon(self.port):
            print(f"ERROR: Another daemon is already running on port {self.port}.", file=sys.stderr)
            print("Stop it first: prebrief daemon stop", file=sys.stderr)
            sys.exit(1)

        from prebrief import __version__
        from prebrief.embedder import MODEL_REPO

        print(f"PreBrief Search Daemon v{__version__}", file=sys.stderr)
        print(f"Model: {MODEL_REPO}", file=sys.stderr)
        print(f"Loading embedding model...", file=sys.stderr)
        t0 = time.monotonic()
        self._load_model()
        load_time = time.monotonic() - t0
        print(f"Model loaded in {load_time:.1f}s", file=sys.stderr)

        # Load config and FAISS index
        from prebrief.config import load_config

        self._config = load_config()
        self._load_index()
        if self._faiss_index is not None:
            print(f"Index loaded: {self._faiss_index.ntotal} chunks", file=sys.stderr)
        else:
            print("No index found (run: prebrief rebuild-index)", file=sys.stderr)

        # Patch embedder and indexer to use our cached state
        self._setup_search_pipeline()

        # Start HTTP server (disable SO_REUSEADDR on Windows to prevent
        # two daemons binding the same port simultaneously)
        _Handler.daemon = self

        class _ExclusiveServer(ThreadingHTTPServer):
            allow_reuse_address = False

        try:
            server = _ExclusiveServer(("127.0.0.1", self.port), _Handler)
        except OSError as e:
            print(f"ERROR: Cannot bind port {self.port}: {e}", file=sys.stderr)
            sys.exit(1)
        server.timeout = 1.0  # Poll for idle/stop every 1 second

        self._running = True
        self._last_activity = time.monotonic()
        self._write_pid()

        if self.idle_timeout > 0:
            mins = self.idle_timeout / 60
            timeout_msg = f"auto-stops after {mins:.0f} min idle" if mins == int(mins) else f"auto-stops after {mins:.1f} min idle"
        else:
            timeout_msg = "no idle timeout"
        print(f"Listening on http://127.0.0.1:{self.port} ({timeout_msg})", file=sys.stderr)
        print(f"Stop: Ctrl+C or 'prebrief daemon stop'", file=sys.stderr)
        print(file=sys.stderr)

        try:
            while self._running:
                if self.idle_timeout > 0 and time.monotonic() - self._last_activity > self.idle_timeout:
                    print("Idle timeout reached, shutting down.", file=sys.stderr)
                    break
                server.handle_request()
        except KeyboardInterrupt:
            print("\nDaemon interrupted.", file=sys.stderr)
        finally:
            server.server_close()
            self._remove_pid()
            print("Daemon stopped.", file=sys.stderr)


# ── Daemon management helpers (used by CLI and embedder) ─────────────

def read_pid_info() -> dict | None:
    """Read daemon PID file. Returns {"pid": int, "port": int} or None."""
    try:
        if PID_FILE.exists():
            info = json.loads(PID_FILE.read_text())
            pid = info["pid"]
            if _is_process_alive(pid):
                return info
            PID_FILE.unlink(missing_ok=True)
    except Exception:
        pass
    return None


def _is_process_alive(pid: int) -> bool:
    """Check if a process with the given PID exists."""
    if sys.platform == "win32":
        import ctypes
        kernel32 = ctypes.windll.kernel32
        SYNCHRONIZE = 0x00100000
        handle = kernel32.OpenProcess(SYNCHRONIZE, False, pid)
        if handle:
            kernel32.CloseHandle(handle)
            return True
        return False
    else:
        try:
            os.kill(pid, 0)
            return True
        except OSError:
            return False


def ping_daemon(port: int | None = None) -> bool:
    """Check if daemon is alive and responsive via HTTP GET /ping."""
    if port is None:
        info = read_pid_info()
        if info is None:
            return False
        port = info["port"]

    try:
        from urllib.request import urlopen

        resp = urlopen(f"http://127.0.0.1:{port}/ping", timeout=2)
        data = json.loads(resp.read())
        return data.get("status") == "ok"
    except Exception:
        return False


def stop_daemon() -> bool:
    """Send stop command to the daemon via HTTP POST /stop."""
    info = read_pid_info()
    if info is None:
        return False

    try:
        from urllib.request import Request, urlopen

        req = Request(f"http://127.0.0.1:{info['port']}/stop", data=b"{}", method="POST")
        req.add_header("Content-Type", "application/json")
        resp = urlopen(req, timeout=5)
        data = json.loads(resp.read())
        return data.get("status") == "stopping"
    except Exception:
        return False


def start_daemon_background(port: int = DEFAULT_PORT, idle_timeout: int = IDLE_TIMEOUT) -> bool:
    """Start the daemon as a detached background process. Returns True if launched."""
    import subprocess

    if ping_daemon(port):
        return True

    # Resolve the venv Python reliably. sys.executable is correct when called
    # from the venv, but in hook context the command explicitly uses the venv
    # Python, so sys.executable should be correct. As a safety check, verify
    # it's not the Windows Store redirect stub.
    python = sys.executable
    if "WindowsApps" in python:
        # Fallback: find Python next to this source file (editable install)
        fallback = Path(__file__).resolve().parent.parent.parent / ".venv" / "Scripts" / "python.exe"
        if fallback.exists():
            python = str(fallback)
    venv_python = Path(python)
    cmd = [
        str(venv_python.resolve()), "-m", "prebrief.daemon",
        "--port", str(port),
        "--idle-timeout", str(idle_timeout),
    ]

    env = os.environ.copy()
    src_dir = str(Path(__file__).resolve().parent.parent)
    env["PYTHONPATH"] = src_dir + os.pathsep + env.get("PYTHONPATH", "")

    if sys.platform == "win32":
        # Use Windows 'start /b' via cmd.exe to fully detach the daemon
        # from the parent process tree, so the daemon survives the
        # caller exiting. Direct subprocess.Popen with DETACHED_PROCESS
        # is not always sufficient when the parent process group is
        # cleaned up by its own parent (shell, IDE, agent runner, etc).
        python_str = str(venv_python.resolve())
        pythonpath_val = env["PYTHONPATH"]
        shell_cmd = f'cmd /c "set PYTHONPATH={pythonpath_val}&& start /b "" {python_str} -m prebrief.daemon --port {port} --idle-timeout {idle_timeout}"'
        subprocess.Popen(
            shell_cmd,
            shell=True,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            close_fds=True,
            env=env,
        )
    else:
        subprocess.Popen(
            cmd,
            start_new_session=True,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            env=env,
        )

    return True


# ── Entry point for running daemon directly ──────────────────────────

def _main() -> None:
    import argparse

    parser = argparse.ArgumentParser(description="PreBrief search daemon")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--idle-timeout", type=int, default=IDLE_TIMEOUT)
    args = parser.parse_args()

    daemon = SearchDaemon(port=args.port, idle_timeout=args.idle_timeout)
    daemon.run()


if __name__ == "__main__":
    _main()
