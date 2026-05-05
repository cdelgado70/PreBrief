# PreBrief

PreBrief is a dynamic knowledge injection layer for AI coding agents. It enhances prompts with relevant knowledge via semantic search across your skill library and personal notes, delivered through a VSCode companion extension. The agent gets your deployment steps, internal tools, and architecture decisions in its context from the first turn — without you having to explain anything.

**Why this exists.** AI coding agents discover skills by reading their descriptions at session start. This works for a handful of skills but breaks down at scale: descriptions compete for attention, the agent picks the wrong one, and each description costs tokens on every turn. PreBrief replaces this with per-prompt semantic search — write as many SKILL.md files as you want, and only the relevant one gets injected.

**How it works.** You type a prompt in the PreBrief VSCode extension (`Ctrl+Alt+P`). PreBrief searches your SKILL.md files (and optionally a personal knowledge base like Mindshelf), prepends the most relevant context, and copies the enhanced prompt to your clipboard. You paste into your agent and submit. The injected context appears as part of your message — no hook framing, full attention from the model.

## Quick Start

```bash
# Clone and install
git clone https://github.com/cdelgado70/PreBrief.git
cd PreBrief
python -m venv .venv

# Windows
.venv\Scripts\python.exe -m pip install -e .

# macOS / Linux
.venv/bin/python -m pip install -e .

# Add your first skill
mkdir -p ~/.claude/skills/deploy-staging
# Create ~/.claude/skills/deploy-staging/SKILL.md (see docs/PREBRIEF_USAGE.md for format)

# Build the index, then try a search
python -m prebrief rebuild-index
python -m prebrief search "deploy to staging"
```

## VSCode Extension

```bash
cd vscode-extension
npm install && npx tsc -p ./
npx @vscode/vsce package --no-dependencies
code --install-extension prebrief-0.1.0.vsix
```

After installing, set `prebrief.projectPath` in VSCode settings to your PreBrief checkout's absolute path (the directory you cloned into). Press `Ctrl+Alt+P` (or `Cmd+Alt+P` on macOS) anywhere to enhance a prompt and copy the enhanced version to your clipboard.

## How It Decides What to Inject

| Score | Action | Example |
|---|---|---|
| ≥ 0.72 (high) | Injects full procedure with strong framing ("do not substitute with general knowledge") | "deploy to staging" → full deploy steps |
| 0.65 – 0.72 (moderate) | Injects up to 3 full sections — the agent picks whichever fits and asks you only if it's uncertain or none fit | "send email" → 3 candidate `gws` commands; agent picks the right one or asks if ambiguous |
| < 0.65 (none) | Nothing injected, zero tokens added | "fix the login bug" → nothing |

Thresholds and behavior are documented in full in [docs/PREBRIEF_USAGE.md](docs/PREBRIEF_USAGE.md).

## CLI Commands

```bash
python -m prebrief rebuild-index         # Rebuild FAISS index from SKILL.md files
python -m prebrief status                # Show indexed skills and chunk counts
python -m prebrief search "query"        # Test a search
python -m prebrief stats                 # Usage analytics (last 7 days)
python -m prebrief daemon start          # Start daemon in background
python -m prebrief daemon stop           # Stop the daemon
python -m prebrief daemon status         # Check if daemon is running
```

## Documentation

| Doc | Contents |
|---|---|
| [docs/PREBRIEF_USAGE.md](docs/PREBRIEF_USAGE.md) | Full user manual, configuration reference, troubleshooting |
| [docs/PREBRIEF_DEV.md](docs/PREBRIEF_DEV.md) | Developer guide, testing, performance benchmarks |

## Background reading

The discovery ceiling and the wrapper-authority problem PreBrief addresses are written up at length in two posts:

- *Skills and the discovery ceiling: why your AI coding agent ignores most of what you install* — link to be added on publication.
- *Hooks and the wrapper-authority problem: why your AI coding agent ignores them* — link to be added on publication.

## Contributing

Issues and PRs welcome. For substantial changes, please open an [issue](../../issues) to discuss before implementing. PreBrief is early — feedback on the search quality, threshold tuning, and integration with agents beyond Claude Code is especially useful.

## License

[MIT](LICENSE).
