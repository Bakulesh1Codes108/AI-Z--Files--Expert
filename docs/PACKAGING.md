# Packaging & Development Guide: Web Iteration vs Native Apps

## Phase 1 — Develop & Test Fast Using the Local Page (`127.0.0.1`)
While tweaking UI layouts, themes, chat flows, or scanner logic, keep running the local Python server directly — edits to `aifm/ui/index.html` or `aifm/*.py` take effect immediately on reload without rebuilding installers:

```bash
python3 -m aifm ui "/path/to/folder" --port 8765
```

---

## Phase 2 — Launch or Pack as a Native Application (All Platforms)
Once your changes are tested and stable, launch or bundle **AI-Z Files Expert** as a standalone desktop/mobile app instead of a browser tab:

### 1. Built-In Chromeless Native Window (`--app`) — Zero Extra Dependencies
Every desktop launcher under `apps/` already passes `--app`, launching Chrome / Microsoft Edge / Brave in frameless native application mode (no URL bar, no browser tabs):
- **macOS (`apps/mac/`):**
  - Double-click `apps/mac/AI-Z-Files-Expert.command`, or build a native Finder `.app` droplet:
    ```bash
    bash apps/mac/build_mac_droplet.sh
    ```
  - Optional standalone executable bundle (only when distributing without Python):
    ```bash
    pyinstaller --noconfirm --windowed --name "AI-Z Files Expert" --add-data "aifm/ui:aifm/ui" aifm/__main__.py
    ```
- **Windows (`apps/windows/`):**
  - Double-click or drag any folder onto `apps/windows/AI-Z-Files-Expert.bat` (launches Edge/Chrome `--app` window via `launch_aifm.ps1`).
  - Optional standalone `.exe` bundle:
    ```powershell
    pyinstaller --noconfirm --windowed --name "AI-Z-Files-Expert" --add-data "aifm/ui;aifm/ui" aifm/__main__.py
    ```
- **Linux (`apps/linux/`):**
  - Run `bash apps/linux/launch_aifm.sh "/path/to/folder"` or copy `apps/linux/ai-z-files-expert.desktop` into `~/.local/share/applications/`.
- **Android (`apps/android/`):**
  - Open `apps/android/` in **Android Studio** to compile a signed `.apk` / `.aab` (`LocalCurator.kt`, `MainActivity.kt`, `themes.json`).
