#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/../.." && pwd)"
TARGET_DIR="${1:-$PWD}"

cd "$REPO_ROOT"
exec python3 -m aifm ui "$TARGET_DIR" --app
