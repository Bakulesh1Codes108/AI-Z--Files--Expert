# AI File Manager

> **Don't build another AI agent. Turn your local filesystem into its memory—and Skills into its hands.**

*Local-first file intelligence built on Agent Skills, deterministic workflows, and Markdown filesystem memory. Shared across Claude Code, Antigravity (Gemini), and any Skills-compatible coding assistant—100% offline on your machine.*

## Why This Exists
Inspired by Unix `/etc` configuration design and Anthropic engineering principles (*"Don't Build Agents, Build Skills Instead"* & *"Building Effective Agents"*):
- **Skills over Agent Sprawl:** Instead of maintaining separate custom agents for renaming, deduplication, or indexing, package modular instructions and scripts into `.agents/skills/` (symlinked to `.claude/skills/`).
- **Filesystem as Memory:** Persist directory state in human- and agent-readable `.aifm/MEMORY.md` + `.aifm/inventory.json` so any general agent inspects it with standard `read_file` / `rg` tools.
- **Deterministic Workflows for Predictable Work:** Counting bytes, walking directory trees, and computing SHA-256 duplicate hashes run in pure local Python (`scripts/fs_memory.py`)—never burned on LLM guesswork.
- **Agents Only for Ambiguous Judgment:** Keep the LLM focused on semantic organization, naming proposals, and dry-run review with explicit user confirmation before any filesystem mutation.

## Quick Start

```bash
# 1. Build local filesystem memory for any folder (read-only on user files)
python3 scripts/fs_memory.py .

# 2. Read the generated Markdown memory
cat .aifm/MEMORY.md

# 3. Run unit tests
python3 -m unittest discover -s tests -v
```

## Layout

- `scripts/fs_memory.py` — Zero-dependency deterministic scanner & `.aifm/MEMORY.md` writer.
- `.agents/skills/local-file-curator/SKILL.md` — Portable skill shared with Claude Code via `.claude/skills`.
- `AGENTS.md` / `CLAUDE.md` — Hard-linked project guardrails (local-first, confirmation before destructive mutations).
- `tests/test_fs_memory.py` — Unit tests for scanning, symlink loop safety, SHA-256 deduplication, and memory output.
