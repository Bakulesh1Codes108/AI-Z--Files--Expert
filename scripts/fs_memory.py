#!/usr/bin/env python3
"""Deterministic local filesystem scanner and Markdown memory generator.

Builds lightweight filesystem-based memory (.aifm/MEMORY.md and inventory.json)
so any generalist coding agent (Claude Code, Antigravity/Gemini, Codex) can
query repository or folder structure with standard file tools instead of
running repeated LLM directory walks.
"""

import argparse
import hashlib
import json
import os
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Set, Tuple

DEFAULT_EXCLUDES = frozenset({
    ".git",
    ".aifm",
    "node_modules",
    "__pycache__",
    ".venv",
    "venv",
    ".DS_Store",
})


def _sha256_file(path: Path, chunk_size: int = 65536) -> str:
    """Compute hex SHA-256 digest of a file using bounded memory."""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while True:
            chunk = handle.read(chunk_size)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def _format_bytes(num_bytes: int) -> str:
    """Return human-readable byte size."""
    value = float(num_bytes)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if value < 1024.0 or unit == "TB":
            return "%d B" % int(value) if unit == "B" else "%.1f %s" % (value, unit)
        value /= 1024.0
    return "%d B" % num_bytes


def scan_directory(
    root: Path,
    excludes: Optional[Iterable[str]] = None,
    top_n: int = 20,
) -> Dict[str, object]:
    """Scan root deterministically without following symlinks."""
    resolved_root = Path(root).resolve()
    excluded: Set[str] = set(DEFAULT_EXCLUDES if excludes is None else excludes)

    entries: List[Dict[str, object]] = []
    ext_counts: Counter = Counter()
    size_buckets: Dict[int, List[Tuple[str, Path]]] = defaultdict(list)
    total_bytes = 0

    for dirpath, dirnames, filenames in os.walk(str(resolved_root), followlinks=False):
        dirnames[:] = sorted(
            d for d in dirnames
            if d not in excluded and not os.path.islink(os.path.join(dirpath, d))
        )
        for name in sorted(filenames):
            if name in excluded:
                continue
            full_path = Path(dirpath) / name
            if os.path.islink(str(full_path)):
                continue
            try:
                stat = full_path.stat()
            except OSError:
                continue

            rel_path = full_path.relative_to(resolved_root).as_posix()
            size = int(stat.st_size)
            ext = full_path.suffix.lower() or "(no ext)"

            total_bytes += size
            ext_counts[ext] += 1
            size_buckets[size].append((rel_path, full_path))
            entries.append({
                "path": rel_path,
                "size": size,
                "ext": ext,
                "mtime": datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc).isoformat(),
            })

    # Only hash files whose byte size is shared by >= 2 files.
    duplicates: List[Dict[str, object]] = []
    for size, candidates in sorted(size_buckets.items(), key=lambda kv: -kv[0]):
        if len(candidates) < 2:
            continue
        by_hash: Dict[str, List[str]] = defaultdict(list)
        for rel_path, full_path in candidates:
            try:
                by_hash[_sha256_file(full_path)].append(rel_path)
            except OSError:
                continue
        for file_hash, paths in by_hash.items():
            if len(paths) > 1:
                duplicates.append({
                    "sha256": file_hash,
                    "size": size,
                    "paths": sorted(paths),
                })

    largest = sorted(entries, key=lambda item: (-int(item["size"]), str(item["path"])))[:top_n]
    return {
        "root": str(resolved_root),
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "total_files": len(entries),
        "total_bytes": total_bytes,
        "extensions": dict(ext_counts.most_common()),
        "largest_files": largest,
        "duplicates": duplicates,
        "files": entries,
    }


def render_markdown(report: Dict[str, object]) -> str:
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

    lines.append("")
    return "\n".join(lines)


def write_memory(root: Path, report: Dict[str, object], out_subdir: str = ".aifm") -> Tuple[Path, Path]:
    """Persist Markdown and JSON memory artifacts inside root/out_subdir."""
    out_dir = Path(root).resolve() / out_subdir
    out_dir.mkdir(parents=True, exist_ok=True)
    md_path = out_dir / "MEMORY.md"
    json_path = out_dir / "inventory.json"
    md_path.write_text(render_markdown(report), encoding="utf-8")
    json_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return md_path, json_path


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Build local Markdown filesystem memory.")
    parser.add_argument("target", nargs="?", default=".", help="Directory to scan (default: .)")
    parser.add_argument("--out", default=".aifm", help="Output folder inside target (default: .aifm)")
    parser.add_argument("--top", type=int, default=20, help="Number of largest files to list")
    args = parser.parse_args(argv)

    target = Path(args.target).resolve()
    if not target.is_dir():
        parser.error("Target is not a directory: %s" % target)

    report = scan_directory(target, top_n=max(1, args.top))
    md_path, json_path = write_memory(target, report, out_subdir=args.out)
    print("Wrote %s and %s (%d files)" % (md_path, json_path, report["total_files"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
