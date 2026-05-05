# PreBrief Developer Guide

> **Purpose of this document:** Developer reference for working on PreBrief's codebase — package structure, design decisions, dependencies, testing (automated and manual), performance benchmarks, and hook integration. This is the "how to change it" document. For user-facing docs, see [PREBRIEF_USAGE.md](PREBRIEF_USAGE.md).

## Setup <!-- type: instruction -->

```bash
# Create virtual environment (Python 3.11+)
python -m venv .venv

# Install in editable mode with dev dependencies
.venv/Scripts/python.exe -m pip install -e ".[dev]"
```

The embedding model (bge-small-en-v1.5, ~130MB) is downloaded from HuggingFace on first use and cached at `~/.prebrief/models/`.

## Package Structure <!-- type: fact -->

All source code lives in `src/prebrief/`. The package follows a pipeline architecture: scan → chunk → embed → index → search → format. The VSCode extension in `vscode-extension/` handles delivery to the user.

```
src/prebrief/
├── __init__.py          # Package version
├── __main__.py          # python -m prebrief → CLI
├── cli.py               # CLI commands: rebuild-index, status, search, stats, daemon
├── config.py            # Load/create ~/.prebrief/config.yaml with defaults
├── daemon.py            # HTTP search daemon: model + index in memory, serves /search
├── chunker.py           # Parse SKILL.md files, split at ## headings into Chunk objects
├── scanner.py           # Scan directories for */SKILL.md, return chunks + mtimes
├── embedder.py          # bge-small-en-v1.5 via ONNX Runtime (mean pooling + L2 norm)
├── indexer.py           # Build/save/load FAISS IndexFlatIP, staleness detection
├── searcher.py          # Hybrid search: FAISS cosine similarity + keyword boost
├── formatter.py         # Confidence tiers (high/moderate/none), injection text formatting
├── mindshelf.py         # Mindshelf REST API connector (GET /api/notes/search)
└── analytics.py         # JSONL logging to ~/.prebrief/analytics/usage.jsonl + stats

vscode-extension/
├── package.json         # Extension manifest, commands, keybindings, settings
├── tsconfig.json
└── src/extension.ts     # Calls daemon /search, copies enhanced prompt to clipboard
```

## Key Design Decisions <!-- type: decision -->

### onnxruntime instead of fastembed

The design doc specifies `fastembed` for embeddings. The implementation uses `onnxruntime` + `tokenizers` + `huggingface-hub` directly because `fastembed`'s transitive dependency `py-rust-stemmers` has no pre-built wheel for Python 3.14 and requires a Rust compiler to build from source. The three direct dependencies provide the same functionality (ONNX model inference with HuggingFace tokenizer) without the Rust build requirement.

The embedding pipeline in `embedder.py`:
1. Downloads the ONNX model and tokenizer from HuggingFace Hub (first run only)
2. Tokenizes input with HuggingFace `tokenizers` (truncation at 512 tokens)
3. Runs inference through `onnxruntime` (CPU, single-threaded)
4. Applies mean pooling over token embeddings (masked by attention)
5. L2-normalizes the output so FAISS inner product = cosine similarity

### Search daemon

Creating an ONNX InferenceSession takes ~4 seconds. The **search daemon** (`daemon.py`) eliminates this — plus Python startup and index loading — by keeping everything in memory in a background HTTP server. The VSCode extension calls the daemon's `/search` endpoint.

Architecture:
- HTTP server on `http://127.0.0.1:<port>` (default 19384) using stdlib `http.server.ThreadingHTTPServer`
- Loads the ONNX model and FAISS index once on startup
- `POST /search` runs the full pipeline: embed → FAISS → Mindshelf → format → returns `{"context": "..."}`
- `POST /embed` serves embedding-only requests (used by CLI `search` command)
- `GET /ping` and `POST /stop` for management
- Auto-exits after idle timeout (default: no timeout; the VSCode extension sets 900s/15min when auto-starting)
- PID file at `~/.prebrief/daemon.pid` tracks the running daemon
- Detects `build_info.json` mtime changes and auto-reloads the index

Typical search latency: **~150ms with Mindshelf disabled (the default)**. With Mindshelf enabled but unreachable, the connect timeout adds ~300ms for a total of ~450ms. With Mindshelf enabled and running, latency depends on Mindshelf's own search response time.

Module patching: the daemon calls `searcher.search()` and other existing functions. To prevent circular calls (searcher → embedder → daemon client → daemon), it sets `embedder._skip_daemon = True` and injects its pre-loaded ONNX session into the embedder globals. It also patches `indexer.load_index` to return its cached FAISS index.

### Section-based chunking

SKILL.md files are split at `##` headings. Each section becomes one FAISS vector. If a section exceeds ~2000 characters (~500 tokens), it is further split at `###` sub-headings. The embedding input prepends context (`skill_name - section_name (description): content`) so the vector captures both what the section is about and where it comes from.

### Hybrid search

Two-pass search in `searcher.py`:
- **Pass 1 (semantic):** Embed the user's prompt, search FAISS by cosine similarity, return top 3×k candidates.
- **Pass 2 (keyword boost):** Extract words from the query and from each result's metadata (skill name, section, tags). Boost scores by `keyword_boost × (overlap / query_words)`. This catches abbreviations ("k8s"), tool names ("gws"), and short prompts that semantic search alone may miss.

### Confidence tiers

Results are formatted based on score thresholds (configurable in `~/.prebrief/config.yaml`):
- **High (≥0.72):** Full section content with direct framing ("Use this procedure... do not substitute with general knowledge").
- **Moderate (0.65–0.72):** Up to 3 full sections (deduplicated by skill) framed for self-selection ("Possibly relevant procedures... pick whichever fits the task; ask the user only if uncertain or none fit").
- **Low (<0.65):** Nothing injected. Zero tokens added.

The formatter uses natural language (no "PreBrief" branding or metadata) so the context reads as part of the user's prompt. This is critical for the VSCode extension delivery mechanism — the agent treats the context as user-provided information, not system metadata.

### Delivery via VSCode extension

PreBrief originally used Claude Code's `UserPromptSubmit` hook, but hooks wrap injected content with a label (`"UserPromptSubmit hook additional context:"`) that causes the model to deprioritize it. This is a known Claude Code limitation (GitHub issues [#28158](https://github.com/anthropics/claude-code/issues/28158), [#23885](https://github.com/anthropics/claude-code/issues/23885), [#20833](https://github.com/anthropics/claude-code/issues/20833)) — the outer framing label determines model compliance, not the inner content. Even explicit OVERRIDE language inside hook output was ignored in testing.

The VSCode extension solves this by delivering context as part of the user prompt:

1. User types prompt in the extension's input box (`Ctrl+Alt+P`)
2. Extension calls daemon's `POST /search` endpoint
3. Context (if any) is prepended to the user's prompt
4. Enhanced prompt is copied to clipboard
5. User pastes into their coding agent — the context appears as their own words

This also means the formatter must output natural language, not system metadata. Headers like `[PreBrief | skill > section | confidence: 0.85]` were replaced with `Use this procedure for deploy-staging (Steps).` — the agent has no idea PreBrief exists, it just sees relevant instructions as part of the user's message.

The `hook.py` module was removed in this transition. The daemon is now the sole backend — the VSCode extension is the sole frontend.

## Dependencies <!-- type: fact -->

Core (in `pyproject.toml`):

| Package | Purpose |
|---|---|
| `faiss-cpu` | Vector similarity search (IndexFlatIP, 384 dimensions) |
| `onnxruntime` | ONNX model inference for bge-small-en-v1.5 |
| `tokenizers` | HuggingFace tokenizer for bge-small-en-v1.5 |
| `huggingface-hub` | Model download and caching |
| `numpy` | Array operations for embeddings |
| `requests` | Mindshelf REST API calls |
| `pyyaml` | Config file parsing |
| `python-dotenv` | Environment variable loading |

Dev: `pytest`, `pytest-cov`

## Runtime Paths <!-- type: fact -->

| Path | Purpose |
|---|---|
| `~/.prebrief/config.yaml` | User configuration (sources, thresholds, search params) |
| `~/.prebrief/index/prebrief.index` | FAISS index file |
| `~/.prebrief/index/prebrief_meta.json` | Chunk metadata (text, source, section, skill name) |
| `~/.prebrief/index/build_info.json` | Build timestamp and source file mtimes (for staleness) |
| `~/.prebrief/analytics/usage.jsonl` | Search event log (query, results, latency) |
| `~/.prebrief/models/` | Cached ONNX model and tokenizer files |
| `~/.prebrief/daemon.pid` | Embedding daemon PID and port (JSON) |

## Testing <!-- type: instruction -->

```bash
# Full suite (downloads model on first run, ~130MB)
PYTHONPATH=src .venv/Scripts/python.exe -m pytest tests/ -v

# Unit tests only (no model download)
PYTHONPATH=src .venv/Scripts/python.exe -m pytest tests/ -v --ignore=tests/test_integration.py
```

Test fixtures are in `tests/fixtures/` — two sample SKILL.md files (`deploy-staging`, `gws-gmail`) used by both unit and integration tests.

Integration tests (`test_integration.py`) build a real FAISS index from the fixtures, run searches, and verify the full pipeline. They use `tmp_path` and patch all path constants to avoid touching `~/.prebrief/`.

### Manual end-to-end testing

These commands verify the full pipeline against a live index. Prerequisites: a built index with the `deploy-staging` skill (`prebrief rebuild-index`).

**On Windows CMD** use `set PYTHONPATH=src&&` instead of `PYTHONPATH=src`.

#### 1. Verify index status

```bash
PYTHONPATH=src .venv/Scripts/python.exe -m prebrief status
```

Expected: 3 chunks from deploy-staging (Prerequisites, Steps, Troubleshooting).

#### 2. Start the daemon and test with curl

```bash
PYTHONPATH=src .venv/Scripts/python.exe -m prebrief.daemon
```

In another terminal:

```bash
echo '{"prompt": "deploy to staging"}' | curl -sf -X POST -H "Content-Type: application/json" -d @- http://127.0.0.1:19384/search
```

Expected: `{"context": "Use this procedure for deploy-staging (Steps)..."}` with ~150ms latency (or ~450ms if Mindshelf is enabled in config but unreachable).

The daemon terminal shows live traffic:

```bash
PYTHONPATH=src .venv/Scripts/python.exe -m prebrief.daemon
```

Each request produces a log line like:

```
[18:27:44] search "deploy to staging" → injected in 45ms
[18:28:01] search "fix the login bug" → skip in 32ms
[18:29:15] embed "deploy to staging" → 384d in 11ms
[18:30:00] ping
```

#### 3. Test all confidence tiers

| Prompt | Expected tier | Expected top score | Context? |
|---|---|---|---|
| `"deploy to staging"` | high | ~0.855 | Yes — full procedure |
| `"how do I rollback a deployment"` | moderate | ~0.699 | Yes — full section with self-selection framing |
| `"check CI status"` | none | ~0.487 | No — empty string |
| `"fix the login bug"` | none | ~0.542 | No — empty string |

Test with curl (daemon must be running):

```bash
echo '{"prompt": "deploy to staging"}' | curl -sf -X POST -H "Content-Type: application/json" -d @- http://127.0.0.1:19384/search
echo '{"prompt": "how do I rollback a deployment"}' | curl -sf -X POST -H "Content-Type: application/json" -d @- http://127.0.0.1:19384/search
echo '{"prompt": "check CI status"}' | curl -sf -X POST -H "Content-Type: application/json" -d @- http://127.0.0.1:19384/search
```

#### 4. Live Claude Code test results (2026-04-05)

Tested with the VSCode extension (`Ctrl+Alt+P`), daemon running in foreground.

| Prompt | Tier | Agent behavior |
|---|---|---|
| "fetch my last email" | moderate | Used `gws gmail` commands as directed by context |
| "deploy to staging" | high | Used exact deploy steps |
| "fix the login bug" | none | No context, agent proceeded normally |

#### 5. Performance benchmarks (measured 2026-04-02)

**Default config (Mindshelf disabled): ~150ms total** — the table below minus the Mindshelf row.

Daemon running, Mindshelf enabled in config but unreachable:

| Component | Time |
|---|---|
| HTTP overhead (VSCode extension → daemon) | ~120ms |
| Embedding inference (ONNX, warm) | ~11ms |
| FAISS search + keyword boost | ~5ms |
| Mindshelf connect timeout (server down) | ~300ms |
| Formatting + analytics + response | ~15ms |
| **Total** | **~450ms** |

Server-side latency (visible in daemon terminal): ~330ms with Mindshelf enabled-but-down; ~30ms with Mindshelf disabled.

## VSCode Extension <!-- type: instruction -->

The VSCode extension (`vscode-extension/`) is a lightweight companion that connects the user to the daemon:

1. On `Ctrl+Alt+P`, pings the daemon to check if it's running
2. If not running, **auto-starts** it in a minimized window via `start /min python.exe -m prebrief.daemon --idle-timeout 900`. Shows a progress spinner ("PreBrief: starting daemon...") until the daemon responds to `/ping`
3. Shows an input box for the user's prompt (only after daemon is confirmed ready)
4. Calls daemon's `POST /search` with `{"prompt": "..."}`
5. Extracts `context` from response
6. Prepends context to prompt, copies to clipboard
7. Focuses Claude Code's input via `claude-vscode.focus` command

The daemon runs outside VSCode (standalone window) so it survives closing individual VSCode windows. It auto-exits after 15 minutes of inactivity — if you use PreBrief again, the extension restarts it.

**Building:**

```bash
cd vscode-extension
npm install
npx tsc -p ./
npx @vscode/vsce package --no-dependencies
code --install-extension prebrief-0.1.0.vsix
```

**Extension settings** (in VSCode settings):

| Setting | Default | Description |
|---|---|---|
| `prebrief.daemonUrl` | `http://127.0.0.1:19384/search` | Daemon endpoint |
| `prebrief.maxContextChars` | `4000` | Truncate context beyond this |
| `prebrief.projectPath` | `""` (must be set) | Absolute path to your PreBrief checkout. Required for the extension to auto-start the daemon. |
