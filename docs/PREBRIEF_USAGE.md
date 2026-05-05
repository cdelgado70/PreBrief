# PreBrief User Manual

> **Purpose of this document:** Complete user manual for PreBrief — installation, configuration, daily workflow, CLI reference, and troubleshooting. This is the "how to use it" document. For quick start, see [README.md](../README.md). For development, see [PREBRIEF_DEV.md](PREBRIEF_DEV.md).

## What PreBrief Does <!-- type: fact -->

PreBrief is a knowledge injection layer for AI coding agents. When you want a context-aware prompt, press `Ctrl+Alt+P` in VSCode to type it — PreBrief searches your knowledge sources (SKILL.md files, and optionally a personal knowledge base like Mindshelf), prepends relevant context, and copies the enhanced prompt to your clipboard. You paste it into your agent and the context appears as part of your message.

The result: the agent knows things it wouldn't otherwise know — your deployment procedures, your CLI tools, your architectural decisions — from the very first turn, without you having to explain them.

**When PreBrief helps:**
- You have org-specific procedures that differ from defaults (deployment steps, compliance checks)
- You use CLI tools the agent doesn't know about (gws, internal tools)
- You have a personal knowledge base (e.g., Mindshelf) with domain knowledge — architecture decisions, research notes
- You have many SKILL.md files and the agent keeps ignoring them

**When PreBrief doesn't help:**
- Standard tasks the agent already knows (git, docker, kubectl basics)
- You only have a few skills and the agent uses them reliably

**Real-world example:** Without PreBrief, asking your coding agent to "fetch my last email" typically results in the agent fumbling — running `gws --help` to discover subcommands, trying built-in MCP connectors, or hallucinating API calls. This happens even when a `gws-gmail` SKILL.md file exists, because the agent's skill discovery competes with hundreds of other descriptions. You have to interrupt, tell the agent "you have a skill for this", and guide it to the right commands manually.

With PreBrief, the same prompt gets the relevant `gws gmail` commands injected automatically. The agent:
- Uses the correct CLI commands from the first turn, no fumbling
- Fetches email headers with `format: "metadata"` (a few KB) instead of `format: "full"` (145KB)
- Correctly handles Python encoding on Windows (`PYTHONIOENCODING=utf-8`)

The difference: without PreBrief you babysit the agent; with PreBrief it works independently.

---

## Installation <!-- type: instruction -->

### Step 1: Create a virtual environment

```bash
cd <path-to-prebrief>
python -m venv .venv
```

A **virtual environment** (venv) is an isolated Python installation inside the project directory (`.venv/`). Packages you install here don't affect your system Python or other projects, and vice versa. Think of it as a sandbox — PreBrief's dependencies (FAISS, ONNX Runtime, etc.) live inside `.venv/` and won't conflict with anything else on your machine.

After creating it, you use `.venv\Scripts\python.exe` instead of `python` to run commands — this ensures you're using the sandboxed Python with the right packages.

### Step 2: Install PreBrief and its dependencies

```bash
.venv\Scripts\python.exe -m pip install -e ".[dev]"
```

This command does two things:

1. **Installs all dependencies** listed in `pyproject.toml` (FAISS, ONNX Runtime, tokenizers, etc.) — these are downloaded from PyPI and installed into `.venv/` normally.

2. **Registers the `prebrief` package itself** in "editable" mode (the `-e` flag). Without `-e`, pip would *copy* the source code from `src/prebrief/` into `.venv/Lib/site-packages/`. With `-e`, it creates a link instead — so Python reads directly from `src/prebrief/`. This means any code changes take effect immediately without reinstalling. If you're only using PreBrief (not developing it), the `-e` flag makes no practical difference — `pip install .` (without `-e`) would work identically.

The `[dev]` part installs optional development dependencies (pytest for running tests). You can omit it if you don't plan to run tests: `.venv\Scripts\python.exe -m pip install -e .`

After running this command, you'll notice a `src/prebrief.egg-info/` directory appear in the project. This is a metadata directory created automatically by pip — it contains files that tell Python where the `prebrief` package lives and what its dependencies are. It's how the editable install "link" works under the hood. It's a build artifact, not source code — it's already in `.gitignore` and you can safely ignore it.

`pyproject.toml` is the modern Python equivalent of `requirements.txt`. It declares the project's dependencies, metadata, CLI entry points, and test configuration in one file.

The install also creates a `prebrief.exe` command inside `.venv/Scripts/` thanks to this entry in `pyproject.toml`:

```toml
[project.scripts]
prebrief = "prebrief.cli:main"
```

This means you can run PreBrief commands without `PYTHONPATH=src ... -m prebrief`. There are two ways:

```bash
# Option A: Use the full path to the installed command (works from any directory)
<path-to-prebrief>\.venv\Scripts\prebrief.exe rebuild-index

# Option B: Activate the venv, then just use the command name
.venv\Scripts\activate       # adds .venv\Scripts\ to your PATH for this terminal session
prebrief rebuild-index       # works from any directory while venv is active
prebrief search "deploy"
deactivate                   # exit the venv when done
```

The rest of this manual uses the explicit `PYTHONPATH=src .venv\Scripts\python.exe -m prebrief` form because it works without activation and makes the mechanics visible. But once you're comfortable, the shorter forms above are equivalent.

### Step 3: The embedding model (automatic)

On first use (when you run `rebuild-index` or trigger the daemon for the first time), PreBrief downloads the **bge-small-en-v1.5** embedding model (~130MB) from HuggingFace. This is a small neural network that converts text into numerical vectors for search. It downloads once and is cached at `~/.prebrief/models/`.

Loading the model from cache takes ~4 seconds — fast enough for one-off CLI use but noticeable when invoked per-prompt. The **embedding daemon** solves this by keeping the model in memory between requests, reducing per-search latency to ~150ms. The VSCode extension auto-starts the daemon on first use; see the Daemon section under CLI Reference for details.

---

## Core Concepts <!-- type: fact -->

### Knowledge Sources

PreBrief searches two types of sources:

1. **SKILL.md files** — Markdown files that teach the agent how to do specific tasks. They follow the [Agent Skills standard](https://agentskills.io). Each file lives in its own directory and has two parts:
   - **YAML frontmatter** — a block at the top of the file between `---` markers containing metadata like `name` and `description`. YAML is a human-readable format for structured data (like JSON but cleaner). The frontmatter identifies the skill but isn't searchable content.
   - **Markdown body** — the actual instructions, organized under `##` headings. Each heading starts a new section that PreBrief indexes separately.

2. **Mindshelf notes (optional)** — A personal knowledge base PreBrief can query as a second source alongside the FAISS skill index. Disabled by default; set `sources.mindshelf.enabled: true` in `~/.prebrief/config.yaml` if you have Mindshelf running on localhost:8002. Any external knowledge base with a similar HTTP search endpoint can be wired in the same way.

### The FAISS Index

PreBrief doesn't read and compare your SKILL.md files directly on every prompt — scanning files and running a neural network from scratch each time would take seconds, too slow for an interactive workflow. Instead, it pre-computes the work.

When you run `prebrief rebuild-index`, PreBrief:
1. Scans your skill directories for SKILL.md files
2. Splits each file into sections at `##` headings (this is called **chunking**)
3. Runs each section through a neural network that converts the text into a **vector** — a list of 384 numbers that mathematically represent the meaning of the text
4. Stores all vectors in a **FAISS index** — a data structure optimized for finding similar vectors fast

**FAISS** (Facebook AI Similarity Search) is a library built by Meta specifically for this: given a query vector, find the most similar vectors among thousands in milliseconds. The index file is small (~750KB for 500 chunks) and searches take under 10ms.

You need to **rebuild the index** whenever you add, change, or remove SKILL.md files. PreBrief detects stale files and tells the agent to rebuild automatically, but you can also do it manually.

### How Search Works

When you type a prompt, PreBrief runs a two-pass search:

**Pass 1 — Semantic search (~5ms):** Your prompt is converted into a vector using the same neural network that indexed the skills. FAISS finds the skill sections whose vectors are closest to your prompt's vector — meaning they're most similar in *meaning*, not just keywords. "Ship the new version" matches "deploy to production" even though they share no words.

**Pass 2 — Keyword boost (~2ms):** Pure semantic search can miss abbreviations ("k8s" for Kubernetes), tool names ("gws"), or very short prompts. So PreBrief also checks if words from your prompt appear literally in skill names, section titles, or tags, and boosts those results' scores.

The two passes produce a **combined score** using simple addition: `combined = semantic_score + keyword_boost`. The semantic score is a cosine similarity between 0 and 1 (how close the prompt's vector is to the chunk's vector). The keyword boost is `0.1 × (matching_words / total_query_words)` — so if your 4-word prompt has 2 words that appear in a skill's name or section title, the boost is `0.1 × 2/4 = 0.05`. The boost is intentionally small: it's a tiebreaker, not a replacement for semantic meaning. The combined score is capped at 1.0.

This score determines what gets injected:
- **High confidence (≥0.72):** Injects the full skill section with natural framing ("Use this procedure... do not substitute with general knowledge").
- **Moderate confidence (0.65–0.72):** Injects up to 3 full skill sections (deduplicated by skill). The agent picks whichever candidate fits the task and asks you only if it's uncertain which fits, or if none of them fit.
- **Low confidence (<0.65):** Injects nothing — zero tokens added. Most prompts ("fix this bug", "add a test") won't match any skill, and that's fine.

Very short prompts (under 3 characters) are skipped. Since you choose when to invoke PreBrief via `Ctrl+Alt+P`, there's no need for skip prefixes — just use your agent's normal input when you don't need enhancement.

### Where Things Live

| Path | What |
|---|---|
| `~/.prebrief/config.yaml` | Your configuration (which directories to scan, thresholds) |
| `~/.prebrief/index/` | The FAISS search index (rebuilt with `prebrief rebuild-index`) |
| `~/.prebrief/analytics/usage.jsonl` | Log of every search PreBrief runs |
| `~/.prebrief/models/` | Cached embedding model (~130MB) |
| `~/.prebrief/daemon.pid` | Daemon state (PID and port) |

The config file is created automatically on first run with sensible defaults.

**Debugging searches:** The VSCode extension auto-starts the daemon in a minimized window (visible in the taskbar). Click it to see live search traffic with scores and injection status. For historical analytics, use `prebrief stats`.

---

## Setting Up Your First Skill <!-- type: instruction -->

You don't need gws or any external tool. You can write your own SKILL.md for any procedure you want the agent to know.

### Step 1: Create a skill directory

```bash
mkdir -p ~/.claude/skills/deploy-staging
```

This is one of PreBrief's default scan locations. Any `SKILL.md` file inside a subdirectory here will be indexed.

### Step 2: Write the SKILL.md

Create `~/.claude/skills/deploy-staging/SKILL.md`:

```markdown
---
name: deploy-staging
description: Deploy the application to the staging environment
---

## Prerequisites

- CI must be green on main branch
- Docker registry credentials must be configured

## Steps

1. Verify CI: `gh run list --branch main --json status`
2. Build container: `docker build --target production -t app:$(git rev-parse --short HEAD)`
3. Deploy: `kubectl apply -k overlays/staging --server-side`
4. Health check: `curl -sf https://staging.example.com/health`

## Troubleshooting

- Auth expired: `gcloud auth login --update-adc`
- Rollback: `kubectl rollout undo deployment/app`
```

The key parts:
- **Frontmatter** (the `---` block at the top): Contains `name` and `description` in YAML format. These identify the skill and are used in keyword boosting, but the actual searchable content comes from the body below.
- **`##` sections**: PreBrief splits the file here — each `##` heading starts a new "chunk" that gets its own vector in the FAISS index. This means a prompt like "deploy to staging" matches the Steps section specifically (high similarity) rather than the whole file (diluted similarity). This is why good `##` headings matter: they determine what PreBrief can find independently.

  Before embedding each chunk, PreBrief prepends context so the neural network knows *what the section is about and where it comes from*. The text sent to the embedding model is: `skill_name - section_name (description): section_content`. For example, the Attachments section from a Gmail skill becomes: `gws-gmail - Attachments (Gmail operations using gws CLI): Download or upload file attachments...`. This prepended context only affects the embedding (how the chunk is found) — the text injected into the agent's context when matched is just the raw section content, without the prefix.

### Step 3: Build the index

```bash
cd <path-to-prebrief>
PYTHONPATH=src .venv\Scripts\python.exe -m prebrief rebuild-index
```

> **What does `PYTHONPATH=src` do?** It tells Python to look for packages in the `src/` directory. Without it, `import prebrief` would fail because Python wouldn't know where to find the code. Since you installed with `pip install -e .`, the package is already registered and `PYTHONPATH` isn't strictly necessary — you could use `prebrief rebuild-index` directly instead (see the shorter command forms in the Installation section). We use the explicit form in this manual to make the mechanics visible.

You should see:

```
Rebuilding index...
Done. Indexed 3 chunks in 1.2s.
```

3 chunks = the 3 sections (Prerequisites, Steps, Troubleshooting). Each `##` heading in your SKILL.md became one chunk in the index.

### Step 4: Test with search

```bash
PYTHONPATH=src .venv\Scripts\python.exe -m prebrief search "deploy the new version to staging"
```

You should see your deploy-staging skill ranked at the top with a high score. Try different phrasings to see how semantic search works — "ship to staging", "push the app to staging environment", and "deploy" should all match, even though the words differ.

### Step 5: Test the daemon

Start the daemon and send a test query:

```bash
# Terminal 1: Start the daemon
PYTHONPATH=src .venv\Scripts\python.exe -m prebrief.daemon

# Terminal 2: Test a search
echo '{"prompt": "deploy to staging"}' | curl -sf -X POST -H "Content-Type: application/json" -d @- http://127.0.0.1:19384/search
```

The daemon returns JSON with the enhanced context:

```json
{"context": "Use this procedure for deploy-staging (Steps).\nThis is specific to this environment..."}
```

If nothing matches, the response is `{"context": ""}`.

---

## Delivery via the VSCode Extension <!-- type: instruction -->

PreBrief delivers context through a VSCode companion extension that enhances your prompt before you paste it into your coding agent.

### Why not hooks?

PreBrief originally used Claude Code's `UserPromptSubmit` hook to inject knowledge automatically on every prompt. The search and embedding pipeline worked correctly — finding the right knowledge and generating exact commands. But the model consistently ignored or deprioritized the injected content.

**The root cause:** Claude Code wraps hook output with a label: `"UserPromptSubmit hook additional context:"`. This framing causes the model to treat the content as low-priority, machine-generated information — regardless of what's inside it. Testing confirmed:

- Even explicit OVERRIDE language (`"IMPORTANT: Follow these steps exactly"`) inside the hook content had zero effect
- The model would ignore the injected `gws gmail` commands and instead attempt to use a built-in MCP connector or make up its own approach
- CLAUDE.md rules placed alongside the same content were followed, because CLAUDE.md gets authoritative framing (`"IMPORTANT: These instructions OVERRIDE any default behavior"`)

This is a known issue documented in multiple GitHub issues ([#28158](https://github.com/anthropics/claude-code/issues/28158), [#23885](https://github.com/anthropics/claude-code/issues/23885), [#20833](https://github.com/anthropics/claude-code/issues/20833)) with no fix from Anthropic as of May 2026. The outer label determines compliance — not the inner content.

**The VSCode extension solution:** By delivering PreBrief's context as part of the user prompt (via clipboard), the model sees it as user-provided information and gives it full attention. In testing, the agent follows injected `gws` commands, uses the correct tools, and even makes smarter decisions (e.g., using `format: "metadata"` instead of fetching a 145KB full email body).

The tradeoff is two extra keystrokes per enhanced prompt (`Ctrl+V`, `Enter`), but the user now chooses when to invoke PreBrief — which turns out to be a better UX than automatic injection on every prompt.

### Using PreBrief with other agents

PreBrief is agent-agnostic at the search and daemon level — any tool can call the daemon's HTTP API on `127.0.0.1:19384`. The included VSCode extension is the reference frontend; it currently auto-focuses Claude Code's input window via the `claude-vscode.focus` command after copying the enhanced prompt to your clipboard. For other agents, you have three options:

1. **Use it as-is.** Skip the auto-focus step — the extension still copies the enhanced prompt to your clipboard. Switch to your agent (Cursor, Codex CLI, Gemini CLI, etc.) and paste manually. This is the simplest path and works today.
2. **Call the daemon directly.** Any script or editor extension can `POST` to `http://127.0.0.1:19384/search` with `{"prompt": "..."}` and receive `{"context": "..."}` back. See the [Daemon HTTP API](#prebrief-daemon-start--stop--status) section for details.
3. **Fork the extension.** The VSCode extension is ~200 lines of TypeScript in `vscode-extension/src/extension.ts` — replacing the `claude-vscode.focus` call with another agent's focus command (or removing it entirely) is a one-line change. Pull requests adding native support for other agents are welcome.

### Installing the extension

```bash
cd <path-to-prebrief>\vscode-extension
npm install
npx tsc -p ./
npx @vscode/vsce package --no-dependencies
code --install-extension prebrief-0.1.0.vsix
```

Reload VSCode after installing (`Ctrl+Shift+P` → "Developer: Reload Window").

### Using the extension

1. **Press `Ctrl+Alt+P`** (or Command Palette → "PreBrief: Enhance Prompt")
2. If the daemon isn't running, the extension **auto-starts it** in a minimized window (visible in the taskbar). A progress spinner shows "PreBrief: starting daemon..." while the model loads (~5-8 seconds on first start).
3. **Type your prompt** in the input box (appears after daemon is ready)
4. PreBrief searches the daemon, prepends relevant context, and copies the enhanced prompt to your clipboard
5. **Paste (`Ctrl+V`) into your coding agent** and submit

When nothing matches, PreBrief copies your original prompt unchanged.

The daemon auto-exits after 15 minutes of inactivity. If you use PreBrief again after that, it restarts automatically.

### Extension settings

| Setting | Default | Description |
|---|---|---|
| `prebrief.daemonUrl` | `http://127.0.0.1:19384/search` | Daemon search endpoint |
| `prebrief.maxContextChars` | `4000` | Truncate context beyond this to keep prompts manageable |

### When to use PreBrief vs normal input

Use **PreBrief** (`Ctrl+Alt+P`) when your prompt involves org-specific tools, deployment procedures, or anything the agent wouldn't know from training data.

Use your **agent's normal input** for standard tasks (git, debugging, writing code) where PreBrief context wouldn't add value.

You choose per-prompt — the two inputs are completely independent.

---

## Adding More Knowledge <!-- type: instruction -->

### More SKILL.md files

Write a SKILL.md for any procedure, tool, or workflow you want the agent to know. Good candidates:

- Internal CLI tools the agent hasn't seen in training data
- Multi-step procedures with org-specific flags or sequences
- API integrations with custom auth or non-standard endpoints
- Compliance or security checklists

Place them in `~/.claude/skills/<name>/SKILL.md` (available in all projects) or `.claude/skills/<name>/SKILL.md` (project-specific).

After adding new files, rebuild:

```bash
PYTHONPATH=src .venv\Scripts\python.exe -m prebrief rebuild-index
```

If you forget, PreBrief detects the stale index and tells the agent to run the rebuild command automatically.

### Custom scan directories

Edit `~/.prebrief/config.yaml` to add directories:

```yaml
sources:
  skills:
    - ~/.claude/skills/          # personal skills (default)
    - .claude/skills/            # current project skills (default)
    - ~/my-team-skills/          # add your own directories
```

### Mindshelf notes (optional)

PreBrief can query Mindshelf's REST API as a second knowledge source on every search, alongside the FAISS skill index. **Disabled by default** — most users don't run Mindshelf, and querying a non-existent server adds ~300ms to every search via the connect timeout.

To enable, edit `~/.prebrief/config.yaml`:

```yaml
sources:
  mindshelf:
    enabled: true
```

Mindshelf must be running on the configured URL (default `http://localhost:8002`). PreBrief calls `GET /api/notes/search?query=<prompt>&limit=5` and merges results with FAISS scores. Any external knowledge base with a compatible HTTP endpoint could be substituted by editing `src/prebrief/mindshelf.py`.

---

## CLI Reference <!-- type: instruction -->

All commands are run from the PreBrief project directory. The general pattern is:

```bash
cd <path-to-prebrief>
PYTHONPATH=src .venv\Scripts\python.exe -m prebrief <command>
```

> **Why `.venv\Scripts\python.exe` and not just `python`?** We use the virtual environment's Python to ensure PreBrief's dependencies (FAISS, ONNX Runtime, etc.) are available. Your system Python doesn't have these packages installed. The `-m prebrief` flag tells Python to run the `prebrief` package as a module — it's equivalent to running a command called `prebrief` but without needing it on your system PATH.

### `prebrief rebuild-index`

Scans all configured skill directories, chunks SKILL.md files at `##` headings, embeds each chunk, and builds a new FAISS index. The index is saved to `~/.prebrief/index/` (three files: the FAISS index, chunk metadata, and build info).

```bash
PYTHONPATH=src .venv\Scripts\python.exe -m prebrief rebuild-index
```

Run this after adding, editing, or removing SKILL.md files. It's fast — indexing 100 skills takes a few seconds. The first run is slower because it downloads the embedding model.

### `prebrief status`

Shows the current index state: how many chunks, when it was built, which skills are indexed, and whether any files have changed since the last build.

```bash
PYTHONPATH=src .venv\Scripts\python.exe -m prebrief status
```

Example output:

```
Index: C:\Users\You\.prebrief\index
Chunks: 7
Built: 2026-04-01 14:30:22
Sources indexed: 2

Skills (2):
  deploy-staging: 3 chunks
  gws-gmail: 4 chunks

Skill directories:
  ~/.claude/skills/
  .claude/skills/
Mindshelf: http://localhost:8002
```

### `prebrief search "query"`

Searches the index and shows ranked results with scores and confidence tiers (`HIGH`, `MOD`, `LOW`). This is the same search the VSCode extension runs, but with human-readable output — useful for testing whether your skills are indexed correctly and whether specific prompts find the right content.

```bash
PYTHONPATH=src .venv\Scripts\python.exe -m prebrief search "deploy to staging"
PYTHONPATH=src .venv\Scripts\python.exe -m prebrief search "download email attachment" -k 3
```

Options:
- `-k` / `--top-k`: Number of results to show (default: 5)

### `prebrief stats`

Shows usage analytics from the JSONL log file. Every time PreBrief handles a search, it logs the query, results, injection type, and latency. This command summarizes that data.

```bash
PYTHONPATH=src .venv\Scripts\python.exe -m prebrief stats              # last 7 days (default)
PYTHONPATH=src .venv\Scripts\python.exe -m prebrief stats -d 30         # last 30 days
PYTHONPATH=src .venv\Scripts\python.exe -m prebrief stats --distribution # score histogram
PYTHONPATH=src .venv\Scripts\python.exe -m prebrief stats --clear        # delete all analytics
```

### `prebrief daemon {start|stop|status}`

Manages the **embedding daemon** — a background process that keeps the ONNX model loaded in memory, eliminating the ~4-second model load overhead on each search.

```bash
PYTHONPATH=src .venv\Scripts\python.exe -m prebrief daemon start   # start in background
PYTHONPATH=src .venv\Scripts\python.exe -m prebrief daemon stop    # stop the daemon
PYTHONPATH=src .venv\Scripts\python.exe -m prebrief daemon status  # check if running
```

**How it works:** The daemon is an HTTP server on `127.0.0.1:19384` that keeps the ONNX model and FAISS index loaded in memory. The VSCode extension calls the daemon's `/search` endpoint — no Python startup, no model loading, no index loading. Total latency: ~450ms.

**Auto-start:** The VSCode extension starts the daemon automatically on first use. It opens in a minimized window (visible in the taskbar for debugging) and auto-exits after 15 minutes of inactivity. You don't need to manage the daemon manually.

**Stopping:** Close the daemon window (X button), use `prebrief daemon stop`, or let it idle-timeout. The extension restarts it automatically on next use.

**HTTP API:**
- `POST /search` — full search pipeline (what the VSCode extension calls)
- `POST /embed` — embedding only (used by CLI search)
- `GET /ping` — health check
- `POST /stop` — graceful shutdown

You can test the API directly: `curl http://127.0.0.1:19384/ping`

**Idle timeout:** By default, the daemon runs until stopped (Ctrl+C or `prebrief daemon stop`). Set `daemon.idle_timeout` to a positive number of seconds (e.g. `600` for 10 minutes) if you want it to auto-exit after a period of inactivity.

**Index reloading:** When you run `prebrief rebuild-index`, the daemon automatically detects the updated index and reloads it on the next search request. No restart needed.

### `prebrief stats`

The stats help you understand how PreBrief is performing:
- **High % too low?** Your skills may not match your typical prompts well. Try rephrasing `##` headings to match how you'd naturally describe the task.
- **High % too high (false positives)?** Raise the high threshold in config.
- **Top sources** shows which skills are most valuable — these are candidates for promotion to AGENTS.md.

---

## Configuration Reference <!-- type: instruction -->

The config file at `~/.prebrief/config.yaml` is created automatically on first run. Every key, its default, and what it controls:

### `sources` — where PreBrief finds knowledge

| Key | Default | Description |
|---|---|---|
| `sources.skills` | `["~/.claude/skills/", ".claude/skills/"]` | Directories to scan for SKILL.md files. Each skill lives in its own subdirectory: `<dir>/<name>/SKILL.md`. The `~` path is global (all projects); the `.claude/skills/` path is relative to the current project. Add your own directories to this list. |
| `sources.mindshelf.url` | `http://localhost:8002` | Mindshelf REST API endpoint. Used only when `enabled: true`. |
| `sources.mindshelf.enabled` | `false` | Set to `true` to query Mindshelf as a second knowledge source on every search. When `true` but Mindshelf isn't running, PreBrief skips it silently with a ~300ms connect timeout per search — leave `false` if you don't run Mindshelf. |

### `thresholds` — when to inject

| Key | Default | Description |
|---|---|---|
| `thresholds.high` | `0.72` | Score at or above this: inject full section content with "follow exactly" framing. |
| `thresholds.moderate` | `0.65` | Score at or above this (but below high): inject up to 3 full skill sections (deduplicated). The agent picks whichever fits the task; asks the user only if uncertain or none fit. |

Scores are cosine similarity (0 = unrelated, 1 = identical meaning). Below `moderate`, nothing is injected — zero tokens added.

**Tuning:** If PreBrief injects irrelevant content too often, raise `high` (e.g., 0.85). If it misses relevant content, lower `moderate` (e.g., 0.55). Use `prebrief stats --distribution` to see score distributions and guide tuning.

### `search` — how search works

| Key | Default | Description |
|---|---|---|
| `search.top_k` | `10` | Maximum results to consider before filtering by confidence. Higher = slightly slower but may catch more. |
| `search.keyword_boost` | `0.1` | Weight for keyword matches in skill names, sections, and tags. Formula: `boost = 0.1 × (matching_words / query_words)`. A light tiebreaker — enough for abbreviations ("k8s") and tool names ("gws") without overpowering semantic meaning. |
| `search.max_injection_tokens` | `800` | Token budget cap per prompt. Prevents flooding the agent's context. ~4 chars/token, so 800 tokens ≈ 3,200 characters. |

### `daemon` — search daemon settings

| Key | Default | Description |
|---|---|---|
| `daemon.port` | `19384` | HTTP port for the daemon. Only change if 19384 conflicts with something on your machine. |
| `daemon.idle_timeout` | `0` | Seconds of inactivity before the daemon auto-exits. `0` = no timeout (runs until stopped). The VSCode extension overrides this to 900s (15 min) when auto-starting the daemon. |
| `daemon.auto_start` | `false` | When using CLI commands and the daemon isn't running, auto-launch it in the background. The VSCode extension has its own auto-start mechanism and ignores this setting. |

### `embedding` — model settings (advanced)

| Key | Default | Description |
|---|---|---|
| `embedding.model` | `BAAI/bge-small-en-v1.5` | HuggingFace model repo for embeddings. Changing this requires rebuilding the index. |
| `embedding.dimensions` | `384` | Vector dimensions. Must match the model's output. |

### Full default config

```yaml
sources:
  skills:
    - ~/.claude/skills/
    - .claude/skills/
  mindshelf:
    url: http://localhost:8002
    enabled: false

thresholds:
  high: 0.72
  moderate: 0.65

search:
  top_k: 10
  keyword_boost: 0.1
  max_injection_tokens: 800

daemon:
  port: 19384
  idle_timeout: 0
  auto_start: false
```

---

## PreBrief and CLAUDE.md <!-- type: observation -->

You may have seen guidance that CLAUDE.md should be kept short (30-60 lines) and limited to operational rules — build commands, environment quirks, "never do X" pitfalls. That guidance is correct, **but only when a knowledge discovery mechanism exists.**

Here's the problem: CLAUDE.md and AGENTS.md are both loaded into the agent's context on every turn. From the LLM's perspective, they're the same — just text in the context window. The distinction between them is purely about content strategy:

- **CLAUDE.md** focuses on *rules* — how the agent should behave in this project
- **AGENTS.md** focuses on *knowledge discovery* — a compressed index of what documentation exists and where to find it (topic → file path)

When both files exist, each can stay focused and short. But most projects don't have an AGENTS.md file. And without PreBrief or AGENTS.md, keeping CLAUDE.md to "operational rules only" means the agent has **no way to discover** your project-specific procedures, architecture decisions, or documentation structure. It just guesses.

**Without PreBrief (most projects today):** CLAUDE.md should serve both roles. Put operational rules at the top, then add a compact knowledge index section — short entries mapping topics to file paths, like a mini AGENTS.md. This may push the file to 80-120 lines for complex projects, and that's fine. An agent that knows what documentation exists is more valuable than a pristine 40-line CLAUDE.md where the agent is blind to half the project.

**With PreBrief:** CLAUDE.md can stay lean (30-60 lines, operational only). PreBrief dynamically injects relevant knowledge per-prompt, replacing the need for a static knowledge index in CLAUDE.md. This is one of PreBrief's practical benefits — it lets you keep CLAUDE.md clean and focused without sacrificing knowledge discovery.

---

## Troubleshooting <!-- type: instruction -->

**"No index found"** — Run `prebrief rebuild-index`. The FAISS index must be built before search can work — there's nothing to search without it.

**"Indexed 0 chunks"** — No SKILL.md files found in your configured directories. Verify:
1. Files exist at the expected path: `~/.claude/skills/<name>/SKILL.md` (note: the file must be named exactly `SKILL.md`, inside a subdirectory)
2. Check `~/.prebrief/config.yaml` to confirm the `sources.skills` list includes the right directories
3. Run `prebrief status` to see what directories PreBrief is scanning

**Daemon returns empty context** — Normal when nothing matches above the moderate threshold (0.65). Run `prebrief search "your prompt"` to see scores. If results appear but below 0.65, consider lowering the `moderate` threshold in config.

**"Sending unauthenticated requests to the HF Hub"** — Harmless warning from HuggingFace Hub. The embedding model is public and already cached locally; this message appears because no `HF_TOKEN` is set. No functional impact.

**Slow first run (~10-30 seconds)** — The embedding model (~130MB) downloads from HuggingFace on first use. Subsequent runs load from cache. The model cache is at `~/.prebrief/models/` — delete this directory to force a fresh download.

**`ImportError` or `ModuleNotFoundError`** — You're probably running with the system Python instead of the venv Python. Make sure you're using `.venv\Scripts\python.exe`, not `python`. Also verify `PYTHONPATH=src` is set in the command.

**Mindshelf errors** — Mindshelf is disabled by default, so most users see nothing here. If you've enabled Mindshelf in config but the server isn't running, PreBrief skips it silently — but the connect timeout adds ~300ms per search. Set `sources.mindshelf.enabled: false` if you don't actually use Mindshelf.

**VSCode extension says daemon could not be started** — The extension auto-starts the daemon, but it may fail if the Python venv is broken or the `prebrief.projectPath` setting points to the wrong directory. Check the setting in VSCode Settings (`Ctrl+,` → search "prebrief"). You can also start the daemon manually: `PYTHONPATH=src .venv/Scripts/python.exe -m prebrief.daemon`.

**Stale index warning** — PreBrief detected that SKILL.md files changed since the last index build. The daemon rebuilds automatically in the background. You can also rebuild manually with `prebrief rebuild-index`.

**Agent ignores injected context for a competing tool** — If your agent has a built-in tool for the same domain (e.g. a Gmail MCP connector), add a project-level rule (CLAUDE.md, AGENTS.md, or your agent's equivalent) directing which tool to use:
```
## Google Workspace
- Use `gws` CLI for all Google Workspace operations. Never use claude.ai MCP connectors.
```
PreBrief injects the "how" (procedure), CLAUDE.md controls the "which tool" (behavioral directive).
