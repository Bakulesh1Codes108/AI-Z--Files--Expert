# AI-Z Files Expert (`aifm`)

> **Don't build another AI agent. Turn your local filesystem into its memory—and Skills into its hands.**

*100% local, privacy-hardened AI File Manager built on deterministic Python workflows, zero-bloat local Vision/VLM + algorithmic CV fallbacks, fast `ffmpeg` video scene segmentation, token-minimal AI context packs, Vanna-style self-improving correction memory, hard NSFW vault isolation, and an editable `127.0.0.1` neumorphic/liquid node-flow canvas UI across macOS, Windows, and Android.*

---

## Live UI Previews: 14 Neumorphic / Liquid, Crypto & Gmail-Style Themes

Users can switch themes with 1 click via the **button-like theme ribbon** (`Sci-Fi`, `Blockchain`, `Cipher ZK`, `Robotic`, `Gmail Day`, `Gmail Night`, `Gmail Linen`, `Oceanic`, `Beachy`, `Natural`, `Meditative`, `Creative`, `River`, `Custom Studio`) or open the **Gmail-style Themes Gallery & Custom Theme Studio** to customize colors, backdrop patterns (`dots`, `hex`, `grid`, `waves`, `clean`), glass/neumorphic finish, and liquid arrow droplet streams.

### Sci-Fi Theme (Neumorphic Liquid Canvas + Drag-and-Drop Intake)
![AI-Z Files Expert UI - Sci-Fi Theme](docs/screenshots/ui-scifi.png)

### Blockchain Ledger Theme + Gmail-Style Theme Gallery & Custom Studio
![AI-Z Files Expert UI - Blockchain Theme](docs/screenshots/ui-blockchain.png)

| Cryptography (`Cipher ZK`) | Gmail Daylight (`Gmail Day`) | Files, Learned & Threat Flags (`Oceanic`) |
|---|---|---|
| ![Cipher ZK Theme](docs/screenshots/ui-cryptograph.png) | ![Gmail Day Theme](docs/screenshots/ui-gmail-light.png) | ![Files and Learn](docs/screenshots/ui-files-oceanic.png) |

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

## Separate Customizable Platform Apps (`apps/`)

Each OS has its own isolated, user-customizable app folder so users on every platform can drop folders/files directly without touching shared core code:

- **macOS (`apps/mac/`):**
  - Double-click `apps/mac/AI-Z-Files-Expert.command` or build a native Finder drag-and-drop droplet (`AI-Z Files Expert.app`, git-ignored) via `bash apps/mac/build_mac_droplet.sh`.
  - Customize theme and Apple Vision defaults in `apps/mac/mac_config.json`.
- **Windows (`apps/windows/`):**
  - Drag any folder onto `apps/windows/AI-Z-Files-Expert.bat` (or run `launch_aifm.ps1`) to launch the local `aifm` canvas UI and Recycle-Bin-aware safe workflows.
  - Customize Windows theme, `Inbox_Drop/`, and CLI flags in `apps/windows/windows_config.json`.
- **Android (`apps/android/`):**
  - Offline-first Jetpack/Material Kotlin source (`MainActivity.kt`, `LocalCurator.kt`, `themes.json`, Gradle KTS configs) implementing topic separation, `LEARNED_RULES` override memory, NSFW vault exclusion, and all 8 themes.
  - See `apps/android/README.md` to open and build an APK in Android Studio (Gradle/ADB are not bundled in this repo).

---

## Quick Start (CLI)

```bash
# Scan a messy dump (read-only; builds .aifm/ memory, graph, context pack, and dry-run plan)
python3 -m aifm scan "/path/to/dump"

# Print token-minimal AI brief for Claude or Gemini
python3 -m aifm context "/path/to/dump" --budget 900

# Preview proposed organization (or add --dedupe to flag exact duplicates for Trash)
python3 -m aifm plan "/path/to/dump"

# Launch the local editable node-flow workflow canvas (14 themes, folder picker, organizer chat)
python3 -m aifm ui "/path/to/dump"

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
