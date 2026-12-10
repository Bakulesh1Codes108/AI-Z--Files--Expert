"""Persistent local activity & error log for user visibility and AI self-correction diagnostics."""

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

_MAX_LOG_ENTRIES = 300


def _log_path(aifm_dir: Path) -> Path:
    return Path(aifm_dir) / "activity.jsonl"


def append_log(
    aifm_dir: Path,
    level: str,
    stage: str,
    message: str,
    file_path: str = "",
    fix_hint: str = "",
    is_nsfw: bool = False,
) -> Dict[str, Any]:
    """Append a structured log record cleanly (never writing raw NSFW file paths)."""
    safe_path = "[REDACTED-NSFW]" if is_nsfw else str(file_path or "")
    entry = {
        "ts": datetime.now(timezone.utc).isoformat(),
        "level": str(level or "INFO").upper(),
        "stage": str(stage or "system"),
        "message": str(message or "")[:400],
        "file_path": safe_path[:240],
        "fix_hint": str(fix_hint or "")[:240],
    }
    d = Path(aifm_dir)
    d.mkdir(parents=True, exist_ok=True)
    lp = _log_path(d)
    lines: List[str] = []
    if lp.is_file():
        try:
            lines = [ln for ln in lp.read_text(encoding="utf-8").splitlines() if ln.strip()]
        except OSError:
            lines = []
    lines.append(json.dumps(entry))
    if len(lines) > _MAX_LOG_ENTRIES:
        lines = lines[-_MAX_LOG_ENTRIES:]
    lp.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return entry


def read_logs(aifm_dir: Path, limit: int = 50) -> List[Dict[str, Any]]:
    """Return newest-first activity log entries."""
    lp = _log_path(aifm_dir)
    if not lp.is_file():
        return []
    out: List[Dict[str, Any]] = []
    for ln in lp.read_text(encoding="utf-8", errors="replace").splitlines():
        if not ln.strip():
            continue
        try:
            obj = json.loads(ln)
            if isinstance(obj, dict):
                out.append(obj)
        except Exception:
            continue
    out.reverse()
    return out[: max(1, int(limit))]


def clear_logs(aifm_dir: Path) -> None:
    lp = _log_path(aifm_dir)
    if lp.is_file():
        lp.unlink()


def format_logs_for_ai(aifm_dir: Path, limit: int = 20) -> str:
    """Summarize recent errors, warnings, and fallback logs compactly for AI diagnostics."""
    logs = read_logs(aifm_dir, limit=limit)
    if not logs:
        return "No activity logs recorded yet."
    lines = ["Recent aifm activity & diagnostics log:"]
    for row in logs:
        fp = (" [" + row["file_path"] + "]") if row.get("file_path") else ""
        hint = (" | hint: " + row["fix_hint"]) if row.get("fix_hint") else ""
        lines.append("- %s %s: %s%s%s" % (row.get("level"), row.get("stage"), row.get("message"), fp, hint))
    return "\n".join(lines)
