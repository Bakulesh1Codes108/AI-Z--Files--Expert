#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/../.." && pwd)"
TARGET_DIR="${1:-}"

if [ -z "$TARGET_DIR" ] && command -v osascript >/dev/null 2>&1; then
  TARGET_DIR="$(osascript -e 'POSIX path of (choose folder with prompt "Select a folder to organize with AI-Z Files Expert:")' 2>/dev/null || true)"
fi

if [ -z "$TARGET_DIR" ]; then
  TARGET_DIR="$PWD"
fi

cd "$REPO_ROOT"
exec python3 -m aifm ui "$TARGET_DIR" --app
