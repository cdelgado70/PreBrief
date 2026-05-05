# PreBrief -- Development Rules

## What This Is <!-- type: fact -->

PreBrief is a dynamic knowledge injection layer for AI coding agents. It enhances prompts with relevant knowledge via semantic search, delivered through a VSCode companion extension. User manual: `docs/PREBRIEF_USAGE.md`. Developer guide: `docs/PREBRIEF_DEV.md`.

## Dev Workflow <!-- type: instruction -->

- **Python**: use the venv-specific binary (e.g. `.venv/Scripts/python.exe` on Windows, `.venv/bin/python` on macOS/Linux), not `python` or `python3` directly. On Windows the bare `python` command can be shimmed by the Microsoft Store launcher.
- **Embedding**: uses `onnxruntime` + `tokenizers` directly -- NOT `fastembed`. `fastembed`'s `py-rust-stemmers` dependency fails to build on Python 3.14.
- Always `from dotenv import load_dotenv; load_dotenv()` in standalone scripts that need env vars.
- **Documentation lives in `docs/`** -- never look inside `.venv/`.
- Skills are **SKILL.md files** (Agent Skills standard) -- NOT custom YAML.
- FAISS index: `~/.prebrief/index/` -- rebuilt with `prebrief rebuild-index`.
- Analytics: `~/.prebrief/analytics/usage.jsonl`. Config: `~/.prebrief/config.yaml`.

### Commands

```bash
# Run tests
.venv/Scripts/python.exe -m pytest tests/ -v

# CLI
.venv/Scripts/python.exe -m prebrief rebuild-index
.venv/Scripts/python.exe -m prebrief status
.venv/Scripts/python.exe -m prebrief search "query"
.venv/Scripts/python.exe -m prebrief stats

# Daemon (auto-started by VSCode extension; manual commands for development)
.venv/Scripts/python.exe -m prebrief.daemon          # foreground (see traffic)
.venv/Scripts/python.exe -m prebrief daemon stop
.venv/Scripts/python.exe -m prebrief daemon status

# Test search via curl (daemon must be running)
echo '{"prompt": "deploy to staging"}' | curl -sf -X POST -H "Content-Type: application/json" -d @- http://127.0.0.1:19384/search

# Build VSCode extension
cd vscode-extension && npm install && npx tsc -p ./ && npx @vscode/vsce package --no-dependencies
```

## Documentation Rules <!-- type: instruction -->

Before committing any code change, update the relevant doc. Every feature, bugfix, or behavioral change must be reflected.

The project has three documentation files, each with a distinct purpose and audience:

| File | Purpose | Audience | When to update |
|---|---|---|---|
| `README.md` | Quick-start entry point: what PreBrief is, how to install and run it, daily workflow | New users opening the repo | New features, changed commands, changed workflow |
| `docs/PREBRIEF_USAGE.md` | Complete user manual: installation, configuration (every config key), CLI reference, troubleshooting | Users operating PreBrief | Any user-facing change: new config keys, new CLI commands, changed behavior, new troubleshooting entries |
| `docs/PREBRIEF_DEV.md` | Developer guide: package structure, design decisions, dependencies, testing (automated + manual), performance benchmarks, hook integration | Developers changing the code | Any implementation change: new modules, changed dependencies, new tests, performance changes |

**Key rules:**
- `README.md` should stay short (~100 lines) — it points to USAGE for details
- `PREBRIEF_USAGE.md` is the single source of truth for configuration — every config key must be documented there
- `PREBRIEF_DEV.md` owns performance benchmarks and test procedures
- When adding a new config key, update both `config.py` defaults AND `PREBRIEF_USAGE.md` config reference

