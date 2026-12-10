#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/../.." && pwd)"
APP_OUT="$SCRIPT_DIR/AI-Z Files Expert.app"

TMP_DIR="$(mktemp -d)"
TMP_SCPT="$TMP_DIR/droplet.applescript"
trap 'rm -rf "$TMP_DIR"' EXIT

cat > "$TMP_SCPT" <<EOF
on open droppedItems
  set targetPath to POSIX path of (item 1 of droppedItems)
  tell application "Terminal"
    activate
    do script "cd " & quoted form of "$REPO_ROOT" & " && python3 -m aifm ui " & quoted form of targetPath & " --app"
  end tell
end open

on run
  set chosenAlias to choose folder with prompt "Pick folder for AI-Z Files Expert:"
  set chosenFolder to POSIX path of chosenAlias
  tell application "Terminal"
    activate
    do script "cd " & quoted form of "$REPO_ROOT" & " && python3 -m aifm ui " & quoted form of chosenFolder & " --app"
  end tell
end run
EOF

rm -rf "$APP_OUT"
osacompile -o "$APP_OUT" "$TMP_SCPT"
echo "Built macOS droplet app at: $APP_OUT"
