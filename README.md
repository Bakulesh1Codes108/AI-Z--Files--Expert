# AI-Z Files Expert (`aifm`)

> **Don't build another AI agent. Turn your local filesystem into its memory—and Skills into its hands.**

*100% local, privacy-hardened AI File Manager built on deterministic Python workflows, zero-bloat local Vision/VLM & fast `ffmpeg` video scene segmentation, Markdown + graph filesystem memory, hard NSFW vault isolation, and an editable `127.0.0.1` node-flow canvas UI.*

## Core Capabilities

- **Zero-Bloat Local Intelligence (`aifm/`):** Pure Python 3.7+ stdlib core (`no pip install` required). Uses macOS Apple Vision (`VNClassifyImageRequest`, 0 MB downloads) or optional loopback Ollama (`moondream`, `qwen2.5vl:3b`, `cosmos-reason` on `127.0.0.1:11434`) plus fast `ffmpeg` scene-change keyframe segmentation & motion profiling for videos.
- **Deep Inspection for Common Dumps:** Images, videos, PDFs, Office docs (`.docx`/`.xlsx`/`.pptx` XML), archives (`.zip`/`.tar`), code, CSV, and read-only SQLite DBs.
- **Password-Protected File Guidance:** Detects encrypted ZIP, PDF (`/Encrypt`), and Office files, preserves safe outer metadata, explains why contents are locked, and lets users add/edit/delete their own notes (`.aifm/user_notes.json`) with confirmation.
- **Hard NSFW Isolation (`0700` Vault):** Flags sensitive items locally, blocks them at the Python API boundary from `graph.json`, `MEMORY.md`, browser views, and web lookups, and restores false positives safely via `aifm vault restore`.
- **Editable 6-Stage Node-Flow Canvas (`aifm ui`):** `127.0.0.1` token-authenticated local SVG workflow editor with animated flow wires, editable node rules, **Run / Step / Pause / Stop Anywhere** controls, and zero raw photo pixels served by default.
- **Goal Blueprints (`aifm goal`):** Turn non-NSFW folders into **documentary**, **course**, or **report** blueprints (`.aifm/BLUEPRINT.md`) with `sips`/`ffmpeg` prep recipes for Gemini & Claude.

## Quick Start

```bash
# Scan a messy dump (read-only on your files; writes .aifm/ memory + graph + dry-run plan)
python3 -m aifm scan "/path/to/dump"

# Preview proposed organization (or add --dedupe to flag exact duplicates for Trash)
python3 -m aifm plan "/path/to/dump"

# Launch the local editable node-flow workflow canvas
python3 -m aifm ui "/path/to/dump"

# Generate a documentary / course / report blueprint for Gemini or Claude
python3 -m aifm goal "/path/to/dump" documentary

# Apply only explicitly approved actions (and undo anytime)
python3 -m aifm apply "/path/to/dump" --approve act_1,act_2
python3 -m aifm undo "/path/to/dump"

# Run full test suite
python3 -m unittest discover -s tests -v
```
