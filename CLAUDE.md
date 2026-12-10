# Project Override Layer (`AI FILE MANAGER`)

This file extends (and takes precedence over) the global `dev-toolkit` rules for this workspace only.
`CLAUDE.md` is hard-linked to `AGENTS.md`, and `.claude/skills` symlinks to `.agents/skills` — edit once to update both Antigravity and Claude Code.

## Project Guardrails
- **Local-First File Operations:** Keep all file indexing, embeddings, metadata, and previews strictly local on disk; never transmit user files or directory listings externally.
- **Safe Filesystem Mutations:** Require explicit confirmation before permanently deleting, overwriting, or bulk-moving user files outside temporary/build directories; prefer reversible operations (e.g., Trash or dry-run previews) where applicable.
- **Project-Only Skills:** Place skills specific to this repository under `.agents/skills/<name>/SKILL.md` (automatically shared with Claude Code via `.claude/skills`).
