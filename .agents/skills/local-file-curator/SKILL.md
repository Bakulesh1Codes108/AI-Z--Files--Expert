---
name: local-file-curator
description: >-
  Inspect, summarize, and safely organize local directories using deterministic
  filesystem memory (.aifm/MEMORY.md) before proposing any file moves or cleanups.
  Use when asked to analyze a folder, find duplicates, or curate local files.
---

# Local File Curator

Follow the **Workflow-First, Filesystem-Memory** principle: use deterministic code for counting, sizing, and hashing; reserve agent reasoning for naming, categorization, and safe dry-run proposals.

## Workflow

1. **Check Existing Filesystem Memory First:**
   - Look for `.aifm/MEMORY.md` in the target directory. If fresh, read it with standard file tools (`read_file`, `rg`) instead of scanning manually.
2. **Refresh Deterministically When Needed:**
   - Run the zero-dependency local scanner (read-only on user files):
     ```bash
     python3 scripts/fs_memory.py "<target-dir>"
     ```
   - Inspect `<target-dir>/.aifm/MEMORY.md` (summary, extensions, largest files, SHA-256 duplicates) and `<target-dir>/.aifm/inventory.json` (full paths/timestamps).
3. **Propose Safe, Reversible Changes Only:**
   - Never delete, overwrite, or bulk-move files without explicit user confirmation.
   - Present a **dry-run plan** table (`Action | Source | Destination / Reason`) and prefer Trash / reversible moves over permanent deletion.
