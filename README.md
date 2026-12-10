# AI-Z Files Expert (`aifm`)

> **Don't build another AI agent. Turn your local filesystem into its memory—and Skills into its hands.**

*100% local, privacy-hardened AI File Manager built on deterministic Python workflows, zero-bloat local Vision/VLM + algorithmic CV fallbacks, fast `ffmpeg` video scene segmentation, token-minimal AI context packs, Vanna-style self-improving correction memory, hard NSFW vault isolation, multi-AI provider bridges (`Claude Code`, `Gemini`, `Antigravity`, `Ollama`, `OpenRouter`), and a minimizable `127.0.0.1` / `--app` desktop workflow UI across macOS, Windows, Linux, and Android.*

---

## Live App Previews: Greenish River Showcase & 14 Themes

The interface keeps top controls ultra-simple (`Run Scan`, `Apply`, nested **`⋯ Options ▾`**, and one scrollable **`Theme ▾`** dropdown), swaps **Horizontal ⇄ Vertical** process flow live, minimizes/shifts tool drawers cleanly, and shows safe non-NSFW thumbnails alongside redacted NSFW Vault cards and project Goal progress.

### River (Greenish Emerald) — Horizontal Flow, Thumbnails Tray & AI Chat Dock
![AI-Z Files Expert UI - Greenish River Theme](docs/screenshots/ui-river.png)

| Vertical Flow Mode (`River`) | Nested Options Menu (`Options inside Options`) | Blockchain Ledger (`Hex Mesh`) |
|---|---|---|
| ![Vertical Mode](docs/screenshots/ui-river-vertical.png) | ![Nested Options](docs/screenshots/ui-river-options.png) | ![Blockchain Theme](docs/screenshots/ui-blockchain.png) |

| Cryptography (`Cipher ZK`) | Gmail Daylight (`Gmail Day`) | Sci-Fi Theme (`Liquid Cyan`) |
|---|---|---|
| ![Cipher ZK Theme](docs/screenshots/ui-cryptograph.png) | ![Gmail Day Theme](docs/screenshots/ui-gmail-light.png) | ![Sci-Fi Theme](docs/screenshots/ui-scifi.png) |

| Oceanic Theme | Beachy (Light) Theme | Natural Theme |
|---|---|---|
| ![Oceanic Theme](docs/screenshots/ui-oceanic.png) | ![Beachy Theme](docs/screenshots/ui-beachy.png) | ![Natural Theme](docs/screenshots/ui-natural.png) |

---

## Prime Feature: Low-Token, Full-Signal AI Context Pack (`aifm context`)

Instead of dumping raw verbose JSON inventories into Gemini or Claude (wasting context window and tokens), `aifm` compiles `.aifm/AI_CONTEXT.md` on every scan—packing topic clusters, keyframe/video summaries, encrypted-file guidance, security alerts, duplicate savings, and learned user corrections into a strict token budget (`~50–80%+` smaller than raw JSON).

```bash
# Generate or query a budget-capped AI brief for Gemini or Claude
python3 -m aifm context "/path/to/dump" --budget 900 --query "shrimp documentary"
```

---

## Self-Improving Correction Memory (`aifm learn`)

Inspired by Vanna-style verified feedback stores, whenever you correct a topic (`Teach Topic` in the UI, `aifm vault restore` on a false positive, or `aifm learn correct`), `aifm` extracts weighted filename/tag signal tokens into `.aifm/learned_rules.json` (with hit counters, zero prompt bloat) and automatically classifies matching future drops (`src=learned`).

```bash
# Teach a topic correction from the CLI
python3 -m aifm learn "/path/to/dump" correct <file_id> --topic "Aquarium-Shrimp" --note "Macro tank photo"

# Inspect all learned local rules
python3 -m aifm learn "/path/to/dump" list
```

---

## Human & AI Guide to Generated Files (`.aifm/`)

| Artifact | Purpose for Humans | Purpose for Gemini / Claude |
|---|---|---|
| `.aifm/AI_CONTEXT.md` | Quick executive digest + token savings telemetry | **Read first** for minimal-token full repo/dump awareness |
| `.aifm/graph.json` | File-to-topic, duplicate, & reference knowledge graph | Structural traversal (`family` vs `aquarium`, hard-link awareness) |
| `.aifm/MEMORY.md` | Human-readable folder summary & inventory | Offline context cache without rescanning media bytes |
| `.aifm/learned_rules.json` | Transparent list of your topic/NSFW overrides | Ensures AI respects your past corrections |
| `.aifm/BLUEPRINT.md` | Step-by-step documentary / course / report shotlist | Ready-to-run `sips` / `ffmpeg` commands (confirmation gated) |
| `.aifm/policy.json` | Editable rules (`ui_theme`, `never_touch_globs`, `vlm_enabled`) | Trust boundary constraints (`User > AI`) |
| `.aifm/vault-nsfw/` | Isolated `0700` local directory (never synced/browsed) | **Strictly blocked** at the Python API boundary |

---

## Core Capabilities

- **Zero-Bloat Local Intelligence (`aifm/`):** Pure Python 3.7+ stdlib core (`no pip install` required). Uses macOS Apple Vision (`VNClassifyImageRequest`), optional loopback Ollama VLM (`127.0.0.1:11434`), **plus deterministic algorithmic CV & byte-entropy fallbacks** (`aifm/algo_classifier.py`) so images, code, docs, and binaries still classify cleanly offline if any VLM fails.
- **Fast Video Scene Segmentation (`aifm/video.py`):** Uses `ffmpeg` keyframe extraction + pixel motion/scene delta physics to summarize action without loading multi-GB weights.
- **Cybersecurity & Encrypted File Guard (`aifm/security.py`, `aifm/metadata.py`):** Flags extension spoofing, double extensions, hidden Unicode stego chars, suspicious payloads, Zip Slip, and office macros (`HIGH RISK` quarantine); detects password-protected ZIP, PDF (`/Encrypt`), and Office files with safe outer metadata and user-editable notes (`aifm note`).
- **Hard NSFW Isolation (`0700` Vault):** Strips `nsfw=true` items from browser APIs, `graph.json`, `AI_CONTEXT.md`, `MEMORY.md`, blueprints, and web lookup queues (`aifm vault restore` recovers false positives safely and records an exemption rule).
- **Drag-and-Drop Intake + Editable Canvas (`aifm ui`):** Drop files directly onto the UI (`POST /api/drop` -> `Inbox_Drop/`) with **Run / Step / Pause / Stop Anywhere** controls that terminate Stage 4 AI subcommands immediately.

---

## Separate Native Desktop / Mobile App Wrappers (`apps/`) & Packaging Guide

During active UI iteration and testing, keep running `python3 -m aifm ui` locally. When ready to use or distribute it as a **standalone application** across platforms (zero browser tab clutter), use the chromeless `--app` launchers or see [docs/PACKAGING.md](docs/PACKAGING.md):

- **macOS (`apps/mac/`):**
  - Double-click `apps/mac/AI-Z-Files-Expert.command` or build a native Finder drag-and-drop droplet (`AI-Z Files Expert.app`, git-ignored) via `bash apps/mac/build_mac_droplet.sh` (both launch `--app` frameless window mode).
- **Windows (`apps/windows/`):**
  - Drag any folder onto `apps/windows/AI-Z-Files-Expert.bat` (or run `launch_aifm.ps1`) to launch Edge/Chrome in standalone `--app` desktop window mode.
- **Linux (`apps/linux/`):**
  - Run `bash apps/linux/launch_aifm.sh` or install `apps/linux/ai-z-files-expert.desktop`.
- **Android (`apps/android/`):**
  - Offline-first Jetpack/Material Kotlin source (`MainActivity.kt`, `LocalCurator.kt`, `themes.json`, Gradle KTS configs); see `apps/android/README.md` to build an `.apk` in Android Studio.

---

## Quick Start (CLI)

```bash
# Scan a messy dump (read-only; builds .aifm/ memory, graph, context pack, and dry-run plan)
python3 -m aifm scan "/path/to/dump"

# Print token-minimal AI brief for Claude or Gemini
python3 -m aifm context "/path/to/dump" --budget 900

# Preview proposed organization (or add --dedupe to flag exact duplicates for Trash)
python3 -m aifm plan "/path/to/dump"

# Launch the local editable workflow canvas (use --app for a chromeless desktop app window)
python3 -m aifm ui "/path/to/dump" --app

# Translate a messy/shorthand file organization command into a permission-gated preview
python3 -m aifm chat "/path/to/dump" "kepp al shrmp pics in fldr Aquarium & creat notes.md"
# Add --confirm after reviewing the preview to execute cleanly (reversible via undo)

# Generate a documentary / course / report blueprint
python3 -m aifm goal "/path/to/dump" documentary

# Apply only explicitly approved actions (and undo anytime)
python3 -m aifm apply "/path/to/dump" --approve act_1,act_2
python3 -m aifm undo "/path/to/dump"

# Run full unit test suite
python3 -m unittest discover -s tests -v
```
