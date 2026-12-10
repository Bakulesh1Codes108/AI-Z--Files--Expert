#!/usr/bin/env python3
"""Backward-compatible shim delegating to aifm.scanner and aifm.graph."""

import argparse
import json
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from aifm.graph import _format_bytes
from aifm.scanner import DEFAULT_EXCLUDES, scan_directory


def render_markdown(report: Dict[str, Any]) -> str:
    """Render scan report as concise agent-friendly Markdown memory."""
    lines = [
        "# Filesystem Memory",
        "",
        "- **Root:** `%s`" % report["root"],
        "- **Generated:** `%s`" % report["generated_at"],
        "- **Total Files:** %d" % report["total_files"],
        "- **Total Size:** %s (%d bytes)" % (
            _format_bytes(int(report["total_bytes"])),
            int(report["total_bytes"]),
        ),
        "",
        "## Extensions",
    ]
    extensions = report.get("extensions") or {}
    if extensions:
        for ext, count in extensions.items():
            lines.append("- `%s`: %d" % (ext, count))
    else:
        lines.append("- *(none)*")

    lines.extend(["", "## Largest Files"])
    largest = report.get("largest_files") or []
    if largest:
        for item in largest:
            lines.append("- `%s` (%s)" % (item["path"], _format_bytes(int(item["size"]))))
    else:
        lines.append("- *(none)*")

    lines.extend(["", "## Exact Duplicates (SHA-256)"])
    duplicates = report.get("duplicates") or []
    if duplicates:
        for group in duplicates:
            joined = ", ".join("`%s`" % p for p in group["paths"])
            lines.append(
                "- %s (`%s…`): %s"
                % (_format_bytes(int(group["size"])), str(group["sha256"])[:12], joined)
            )
    else:
        lines.append("- *(no exact duplicates found)*")

    lines.extend(["", "## Hard Links (Shared Inode)"])
    hard_links = report.get("hard_links") or []
    if hard_links:
        for hl in hard_links:
            joined = ", ".join("`%s`" % p for p in hl["paths"])
            lines.append("- inode `%s`: %s" % (hl["inode"], joined))
    else:
        lines.append("- *(none)*")

    lines.append("")
    return "\n".join(lines)


def write_memory(root: Path, report: Dict[str, Any], out_subdir: str = ".aifm") -> Tuple[Path, Path]:
    """Persist Markdown and JSON memory artifacts inside root/out_subdir."""
    out_dir = Path(root).resolve() / out_subdir
    out_dir.mkdir(parents=True, exist_ok=True)
    md_path = out_dir / "MEMORY.md"
    json_path = out_dir / "inventory.json"
    md_path.write_text(render_markdown(report), encoding="utf-8")
    json_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return md_path, json_path


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Build local Markdown filesystem memory (shim to aifm).")
    parser.add_argument("target", nargs="?", default=".", help="Directory to scan (default: .)")
    parser.add_argument("--out", default=".aifm", help="Output folder inside target (default: .aifm)")
    parser.add_argument("--top", type=int, default=20, help="Number of largest files to list")
    args = parser.parse_args(argv)

    target = Path(args.target).resolve()
    if not target.is_dir():
        parser.error("Target is not a directory: %s" % target)

    report = scan_directory(target, excludes=DEFAULT_EXCLUDES, top_n=max(1, args.top))
    md_path, json_path = write_memory(target, report, out_subdir=args.out)
    print("Wrote %s and %s (%d files)" % (md_path, json_path, report["total_files"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
