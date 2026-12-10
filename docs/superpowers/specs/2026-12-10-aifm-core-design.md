# AI-Z Files Expert (`aifm`) — Core & Visual Workflow Design Specification

**Date:** 2026-12-10  
**Status:** Draft (Pending User Approval)  
**Repository:** `AI-Z--Files--Expert`

---

## 1. Intent & Why

Users drop messy mixes of personal photos, hobby/project media (e.g., family photos mixed with aquarium/fish/shrimp shots), documents, code, videos, and archives into folders. They want:
1. **A 2-layer intelligent sorting pipeline:** First, **local offline knowledge** (magic bytes, EXIF/timestamps, folders, optional local-only vision/text model) inspects and groups files; second, with **explicit user permission**, AI (Gemini or Claude) guides sorting of ambiguous non-sensitive files.
2. **An editable, RPA / node-editor style visual workflow canvas** (like n8n / ComfyUI / video-editor node graphs): icons connected by animated directional flow lines/arrows where users watch files move step-by-step, edit any node's rules, and **pause or stop anywhere**—keeping the user strictly in control (`User > AI`).
3. **Zero-compromise privacy for NSFW/private files:** Flagged NSFW/sensitive files stop at a local `0700` vault gate and **never** touch the internet, AI cloud prompts, or browser previews/thumbnails.

---

## 2. Goals, Non-Goals, and Anti-Goals

### Goals
- **One-command dump intake (CLI + Visual Canvas):** Run headless via CLI (`python3 -m aifm scan <dir>`) or launch the local-only node-flow canvas (`python3 -m aifm ui <dir>`).
- **2-Layer Filtering (Offline First → Permission-Gated AI Second):**
  - *Layer 1 (Offline Local):* Deterministic type/magic-byte detection, EXIF/media/text metadata extraction, local topic/cluster rules (e.g. camera model, timestamps, folder/filename hints, local tags), and optional local-only model hook (`local_vision_hook`, e.g. localhost Ollama) for describing images/media completely offline.
  - *Layer 2 (Permission-Gated AI Assist):* Only for **non-NSFW** ambiguous files when the user approves the AI-Assist node (via UI button or `aifm lookup`), Stage 4 writes approved items to `.aifm/lookup_queue.json` for your active Claude Code / Antigravity session (via `aifm lookup record`) **and**, if `ai_cli_cmd` (e.g. local `claude` or `gemini` CLI) is configured in `policy.json`, can run it as a cancellable local subprocess (supporting live **Stop/Cancel**).
- **Editable Visual Node-Flow Canvas (`127.0.0.1` only, zero external CDNs):**
  - Interactive SVG + vanilla HTML/CSS/JS workflow canvas served by Python stdlib `http.server` (zero `npm install`, zero build step, zero external assets).
  - **Editable 6-stage pipeline (v1):** Drag nodes to arrange layout, click any node to edit rules/topics/destinations/prompts, toggle/skip optional nodes (e.g., skip Stage 4 AI Guide), watch animated flow wires/arrows and live per-node counts, and use **Run / Step / Pause / Stop Anywhere** controls.
  - **No raw media thumbnails by default:** The canvas displays icons, metadata summaries, tags, and node flow cards rather than raw image/video pixels by default—ensuring unverified media (e.g., generic `IMG_1234.jpg` when no local vision hook is configured) never renders raw pixels in the browser.
- **Knowledge Graph & Filesystem Memory:** Emit `.aifm/graph.json` and `.aifm/MEMORY.md` (non-NSFW items only) so Gemini/Claude immediately understands the workspace.
- **Hard-Enforced NSFW Vault (Deferred Move, Immediate Lock):** Stage 3a flags sensitive items locally (`nsfw=true`) in `.aifm/vault-nsfw/vault.json` (`0600`) and **physically strips** them at the Python API boundary from `graph.json`, `MEMORY.md`, `lookup_queue.json`, and all browser API payloads (showing only `vault_locked_count`). Physical file moves into `.aifm/vault-nsfw/` (`0700`) occur **only** on explicit `apply`, preserving the guarantee that Pause/Stop before `apply` moves zero files on disk.
- **Lossless Default & Undo:** Default `plan` keeps all files (`Organized/...` + `vault-nsfw/`); `--dedupe` is opt-in for `~/.Trash`; every `apply` writes `.aifm/history.json` for `undo`.

### Non-Goals
- No cloud hosting, remote sync, telemetry, or always-on background OS daemon.
- No third-party frontend frameworks (`node_modules`) or Python pip dependencies required to run core or UI.
- No automatic deletion, moving, or web searching without explicit user approval.

### Anti-Goals
- Never expose NSFW filenames, paths, thumbnails, or descriptions to the browser UI, `graph.json`, `MEMORY.md`, or external AI/web searches.
- Never allow AI output to override user node edits, `policy.json`, or a Pause/Stop command.
- Never commit `.aifm/` runtime outputs or vaults into git.

---

## 3. Constraints

- **Runtime:** Python 3.7+ standard library only (verified `Python 3.7.6` in workspace); optional OS tools (`mdls`, `file`) or localhost Ollama may be used read-only if available and configured locally.
- **Browser Security Boundary:**
  - `aifm ui` binds strictly to `127.0.0.1` on a local port, requires a per-session secret token (`?key=<token>` + `HttpOnly; SameSite=Strict` cookie), sets `Content-Security-Policy: default-src 'self' 'unsafe-inline'; img-src 'self' data:; connect-src 'self'` (blocking all external network calls from the browser), and **never serves any file path, thumbnail, or description where `nsfw == true`**.
- **Symlink & Collision Safety:** Never follow symlinks during scans; distinguish hard links (`st_ino`) from true duplicates; never overwrite existing files during `apply` or `undo`.

---

## 4. Approaches Considered

1. **Pure CLI + JSON/Markdown Only (Earlier Draft):** Maximum simplicity, but lacks the interactive editable node-flow canvas the user wants for visual step-by-step workflow control.
2. **Heavy React + FastAPI + Daemon:** Rich UI, but adds `npm`/pip supply chain bloat, breaks zero-dependency community setup, and widens attack surface.
3. **Chosen Hybrid — Pure Python Local Core + Zero-Build Local Node-Flow Canvas (`127.0.0.1`):** Keeps the core 100% stdlib Python CLI + `.aifm/` filesystem memory while adding a lightweight, zero-CDN, token-authenticated local SVG node-graph UI with Pause/Stop/Edit controls and API-level NSFW stripping.

---

## 5. Architecture & Visual Flow

```text
  [1. Dump Intake] ──(animated flow)──> [2. Local Scan & Metadata]
                                               │
                 ┌─────────────────────────────┴─────────────────────────────┐
                 ▼ (nsfw=true: HARD LOCK)                                    ▼ (nsfw=false)
        [3a. 0700 Vault Gate]                                     [3b. Layer 1: Local Filter]
      (No browser/AI/web access)                               (Rules, EXIF, optional local model)
                                                                             │
                                                                             ▼ (User Permission Gate)
                                                                  [4. Layer 2: AI Guide (Optional)]
                                                                (Refines ambiguous e.g. Family vs Shrimp)
                                                                             │
                                                                             ▼ (User Edit / Approve / Stop)
                                                                  [5. Shift & Organize + Undo Log]
```

### Core Modules (`aifm/` package + `scripts/fs_memory.py` shim)
- `aifm/scanner.py`: Single-pass deterministic walker (magic bytes, size, `mtime`, `st_ino`, SHA-256 for colliding-size distinct inodes).
- `aifm/metadata.py`: Offline-first deep inspector covering the highest-frequency personal dump formats using stdlib + local OS tools:
  - **Images** (`.jpg`, `.jpeg`, `.heic`, `.png`, `.gif`, `.webp`, `.raw`/`.dng`/`.cr2`/`.nef`): dimensions (`struct`/`sips`), EXIF/camera metadata (`mdls`), plus `aifm/vlm.py` object tagging.
  - **Videos** (`.mp4`, `.mov`, `.mkv`, `.avi`, `.webm`): delegates to `aifm/video.py`.
  - **Documents** (`.pdf`, `.docx`, `.xlsx`, `.pptx`, `.txt`, `.md`, `.rtf`): parses DOCX/XLSX/PPTX XML directly via `zipfile` + `xml.etree.ElementTree`; checks PDF version, `/Title`, `/Count` pages, and `/Encrypt`.
  - **Archives** (`.zip`, `.tar`, `.gz`, `.7z`, `.rar`): member counts, uncompressed size, top entries, encryption check.
  - **Code & Data** (`.py`, `.js`, `.ts`, `.json`, `.csv`, `.sqlite`/`.db`): head snippets/headings, JSON keys, CSV headers/row count, read-only SQLite table names (`?mode=ro`).
  - **Password-Protected / Encrypted Files:** Sets `encrypted=True`, preserves safe outer metadata (size, container type, unencrypted entry names/version), explains *why* internal data could not be read (`encryption_notice`), and guides the user to add manual notes/tags.
  - **User Self-Edited File Info (`.aifm/user_notes.json`):** Merges user-supplied descriptions, tags, and topic overrides (`User > AI`) on top of scanned metadata; adding/editing/deleting user info requires explicit permission (`--confirm` or UI confirmation modal).
- `aifm/video.py`: **Fast Video Scene Segmentation + Motion/Physics Analysis** (handles heavy user video loads without bloating core):
  1. **Stream Probe (`ffprobe`):** Reads duration, resolution, FPS, codecs, and creation metadata without decoding frames.
  2. **Fast Keyframe / Scene Segmentation (`ffmpeg`):** Extracts only scene-change / I-frame keyframes (capped at max 8–12 frames at `384px` into a temp directory) using `select='gt(scene,0.3)',showinfo` so multi-minute videos segment in seconds.
  3. **Motion & Physics-of-Action Layer:** Computes local motion/activity dynamics from scene-cut cadence and inter-frame change scores (`calm/static`, `moderate_motion`, `high_action`), classifies keyframes via `aifm/vlm.py` (Apple Vision zero-download or loopback tiny VLM like `qwen2.5vl:3b` / `moondream`), and supports an optional user-configured **Physical AI** backend (`cosmos-reason` / local VLM endpoint on `127.0.0.1` or `local_video_hook`) for causal spatial-temporal physics descriptions.
- `aifm/vlm.py`: Zero-bloat local vision / tiny-VLM cascade (SHA-256 `.aifm/vlm_cache.json` cache → strictly loopback `127.0.0.1:11434` Ollama tiny VLM like `moondream` / `qwen2.5vl:3b` / `cosmos-reason` with `sips` resize → macOS built-in `/usr/bin/swift` Apple Vision `VNClassifyImageRequest` with 0 MB downloads → custom `local_vision_hook` or metadata-only fallback).
- `aifm/nsfw_guard.py`: Evaluates `.aifm/policy.json` (`always_vault_globs`, `nsfw_keywords`, `allow_non_nsfw`, `never_touch_globs`), built-in conservative offline heuristics, and optional local-only hook. `assert_non_nsfw()` enforces zero exposure to `graph.json`, `MEMORY.md`, `lookup_queue.json`, and `ui_server.py` responses.
- `aifm/graph.py`: Generates `.aifm/graph.json` (non-NSFW `file`, `category`, `topic`, `duplicate_group` nodes + typed edges) and `.aifm/MEMORY.md`.
- `aifm/blueprint.py`: **Goal-Oriented Production Blueprint** (e.g., `documentary`, `course`, `report`). Reads non-NSFW graph/memory + video scene timelines to generate `.aifm/blueprint.json` + `.aifm/BLUEPRINT.md` with chapter/module sequencing, suggested `sips`/`ffmpeg` image-edit steps, safe `ffmpeg` joint-video concat/render command proposals (executed only on explicit user approval), and report/data outlines for Gemini & Claude.
- `aifm/permissions.py`: User-first policy, `plan.json` (lossless by default; `--dedupe` opts into `~/.Trash`), `apply` (explicit ID approval + `.aifm/history.json` undo), `vault` (`list` / `restore <id>`), and `lookup` (`list` / `approve` / `deny` / `record` — zero HTTP inside Python).
- `aifm/ui_server.py` + `aifm/ui/index.html` (plus `app.js` / `styles.css` inline or local `/assets/`):
  - Strictly `127.0.0.1` stdlib `ThreadingHTTPServer` with per-session token auth + strict CSP (`default-src 'self'`).
  - **Editable 6-Stage Canvas:** Renders the 6 pipeline stages (`Dump Intake`, `Local Scan & Metadata`, `NSFW Vault Lock`, `Layer 1 Local Filter`, `Layer 2 AI Guide`, `Shift & Organize`) as draggable nodes with SVG Bézier connectors, directional arrows, and animated progress waves while stages run.
  - **Editable & Controllable Anywhere:** Clicking any node opens an inline inspector to edit rules (e.g., add topic folder `Aquarium/Shrimp`, edit `never_touch_globs`, toggle/skip Stage 4 AI assist, configure `ai_cli_cmd`, or override a destination). Global **Run / Step / Pause / Stop** buttons halt between stages or kill an active Stage 4 subprocess cleanly before any file moves.
  - **Privacy Stripper:** All API responses pass through `sanitize_for_ui()`, which strips `nsfw=true` items completely and exposes only `vault_locked_count`.
- `aifm/cli.py`: `python3 -m aifm <scan|status|plan|apply|undo|vault|lookup|note|ui> <dir>` (`note` adds, edits, or deletes user file descriptions/tags in `.aifm/user_notes.json` only after explicit confirmation).

### Shared AI Skill Integration
- `.agents/skills/local-file-curator/SKILL.md` (shared with Claude Code via `.claude/skills/`): Teaches Gemini & Claude to read `.aifm/MEMORY.md` + `.aifm/graph.json`, act as **Layer 2** only for user-approved non-NSFW items (e.g. distinguishing `Family` vs `Aquarium/Shrimp` from local descriptions/tags), never touch `.aifm/vault-nsfw/`, and defer to user edits and explicit confirmations.

---

## 6. What's Left to the Builder

- Exact HTML/SVG/CSS layout and drag/wire interaction in `aifm/ui/`, plus exact state-machine endpoints (`GET /api/state`, `POST /api/scan`, `POST /api/step`, `POST /api/pause`, `POST /api/stop`, `POST /api/node-config`, `POST /api/apply`, `POST /api/undo`).
- Internal JSON schemas for `plan.json`, `policy.json`, `history.json`, `lookup_queue.json`, and `vault.json`.
- Safe collision handling, unit tests (`unittest`) covering API-level NSFW stripping, pause/stop cancellation, hard-link vs duplicate detection, policy overrides, and apply/undo reversibility.
