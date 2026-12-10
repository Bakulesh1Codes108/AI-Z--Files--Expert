---
name: local-file-curator
description: >-
  Inspect, summarize, and safely organize local directories using deterministic
  filesystem memory (.aifm/MEMORY.md, .aifm/graph.json) and a local 2-layer filter
  before proposing file moves, goal blueprints, or approved lookups. Use when asked
  to analyze a folder, sort photos/videos, create a documentary/course from files,
  or curate local directories.
---

# Local File Curator (`aifm`)

Follow **Workflows for predictable work + Filesystem Memory + User-First Control (`User > AI`)**:

1. **Read Token-Minimal AI Context & Filesystem Memory First:**
   - Read `<target>/.aifm/AI_CONTEXT.md` first (or run `python3 -m aifm context "<target>" --budget 1200 --query "..."`) to get full topic, media, security, and learned-rule signals in minimal tokens before reading raw JSON.
   - Also consult `<target>/.aifm/MEMORY.md` and `<target>/.aifm/graph.json`.
   - If missing or stale, run the offline-first local scan (read-only on user files):
     ```bash
     python3 -m aifm scan "<target>"
     ```
2. **Self-Improving Correction Memory (`aifm learn`):**
   - Whenever the user corrects a classification or topic, record it locally into `<target>/.aifm/learned_rules.json` so future scans apply it automatically:
     ```bash
     python3 -m aifm learn "<target>" correct <file_id> --topic "<Right-Topic>" --note "..."
     python3 -m aifm learn "<target>" list
     ```
3. **Respect Hard NSFW Isolation & Encrypted Files:**
   - **NEVER** read `<target>/.aifm/vault-nsfw/`, request web lookups for `nsfw=true` items, or expose vaulted paths.
   - For password-protected files (`encrypted: true`), share the safe outer metadata and `encryption_notice` explaining why contents are locked, and invite the user to add notes via `python3 -m aifm note <target> add <id> --desc "..."`.
4. **Layer 2 AI Guidance & Per-File Web Lookup (Non-NSFW Only):**
   - Only inspect items flagged `needs_ai_review` or `needs_lookup` with `nsfw == false`.
   - Never search the web for any file unless its status in `.aifm/lookup_queue.json` is explicitly `approved` (`python3 -m aifm lookup <target> approve <id>`), then record the summary via `python3 -m aifm lookup <target> record <id> --summary "..."`.
5. **Production Blueprints (Documentary / Course / Report):**
   - When asked to organize files into a documentary, course, or report, run:
     ```bash
     python3 -m aifm goal "<target>" documentary
     ```
   - Use `.aifm/BLUEPRINT.md` and `.aifm/blueprint.json` to guide image prep (`sips`/`ffmpeg`) and joint video assembly, **always requiring explicit user confirmation before executing edits or renders**.
6. **User-First Mutations, Folder Intake & Organizer Chat:**
   - Launch the editable visual workflow canvas (with **Pick Files**, **Pick Folder** containing all media, **Open Folder Path**, **Chat & Organise**, and 14 switchable themes) locally with:
     ```bash
     python3 -m aifm ui "<target>"
     ```
   - Translate messy/gibberish organization requests into permission-gated previews via `python3 -m aifm chat "<target>" "..."` (always confirm before `--confirm`).
   - Never apply moves without explicit approval (`python3 -m aifm apply <target> --approve <ids>`), and remember `python3 -m aifm undo <target>` reverses the last batch.
