"""Knowledge graph (.aifm/graph.json) and Markdown memory (.aifm/MEMORY.md) builder."""

import json
import re
from collections import defaultdict
from pathlib import Path
from typing import Any, Dict, List, Tuple

from aifm.nsfw_guard import assert_non_nsfw

MD_LINK_RE = re.compile(r"\[[^\]]+\]\(([^)#\s]+)")
PY_IMPORT_RE = re.compile(r"^\s*(?:import|from)\s+([a-zA-Z_][a-zA-Z0-9_\.]*)", re.M)


def _format_bytes(num_bytes: int) -> str:
    value = float(num_bytes)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if value < 1024.0 or unit == "TB":
            return "%d B" % int(value) if unit == "B" else "%.1f %s" % (value, unit)
        value /= 1024.0
    return "%d B" % num_bytes


def build_graph(
    public_files: List[Dict[str, Any]],
    duplicates: List[Dict[str, Any]],
    hard_links: List[Dict[str, Any]],
    root: Path,
) -> Dict[str, Any]:
    """Construct Graphify-compatible node/edge JSON strictly from non-NSFW files."""
    resolved_root = Path(root).resolve()
    nodes: List[Dict[str, Any]] = []
    edges: List[Dict[str, Any]] = []
    seen_nodes = set()

    def add_node(node_id: str, ntype: str, label: str, **extra: Any) -> None:
        if node_id in seen_nodes:
            return
        seen_nodes.add(node_id)
        payload = {"id": node_id, "type": ntype, "label": label}
        payload.update(extra)
        nodes.append(payload)

    path_to_id: Dict[str, str] = {}
    py_stem_to_id: Dict[str, str] = {}

    for item in public_files:
        assert_non_nsfw(item)
        fid = str(item["id"])
        rel = str(item["path"])
        cat = str(item.get("category") or "unknown")
        topic = str(item.get("topic") or "Unsorted")

        path_to_id[rel] = fid
        if rel.endswith(".py"):
            py_stem_to_id[Path(rel).stem] = fid

        add_node(
            fid,
            "file",
            rel,
            category=cat,
            topic=topic,
            size=item.get("size", 0),
            description=item.get("description", ""),
            tags=item.get("tags", []),
            encrypted=bool(item.get("encrypted", False)),
            threat_level=item.get("threat_level", "none"),
            security_flags=item.get("security_flags", []),
        )

        cat_id = "cat:" + cat
        add_node(cat_id, "category", cat)
        edges.append({"source": fid, "target": cat_id, "type": "belongs_to"})

        topic_id = "topic:" + topic
        add_node(topic_id, "topic", topic)
        edges.append({"source": fid, "target": topic_id, "type": "in_topic"})

    for group in duplicates:
        public_paths = [p for p in group.get("paths", []) if p in path_to_id]
        if len(public_paths) < 2:
            continue
        gid = "dup:" + str(group["sha256"])[:12]
        add_node(gid, "duplicate_group", "Duplicate (%s)" % _format_bytes(int(group["size"])))
        for p in public_paths:
            edges.append({"source": path_to_id[p], "target": gid, "type": "duplicate_of"})

    # Lightweight local cross-file references (Markdown links + Python imports)
    for item in public_files:
        rel = str(item["path"])
        if not (rel.endswith((".md", ".markdown", ".py"))):
            continue
        fid = path_to_id[rel]
        try:
            text = (resolved_root / rel).read_text(encoding="utf-8", errors="replace")[:32768]
        except OSError:
            continue

        if rel.endswith((".md", ".markdown")):
            base_dir = Path(rel).parent
            for target_raw in MD_LINK_RE.findall(text):
                if target_raw.startswith(("http://", "https://", "mailto:")):
                    continue
                norm = (base_dir / target_raw).as_posix()
                if norm.startswith("./"):
                    norm = norm[2:]
                target_id = path_to_id.get(norm) or path_to_id.get(target_raw)
                if target_id and target_id != fid:
                    edges.append({"source": fid, "target": target_id, "type": "references"})
        elif rel.endswith(".py"):
            for mod in PY_IMPORT_RE.findall(text):
                stem = mod.split(".")[0]
                target_id = py_stem_to_id.get(stem)
                if target_id and target_id != fid:
                    edges.append({"source": fid, "target": target_id, "type": "references"})

    filtered_hard_links = []
    for hl in hard_links:
        pub_hl_paths = [p for p in hl.get("paths", []) if p in path_to_id]
        if pub_hl_paths:
            filtered_hard_links.append({
                "inode": hl.get("inode", ""),
                "paths": pub_hl_paths,
            })

    return {
        "directed": True,
        "nodes": nodes,
        "edges": edges,
        "hard_links": filtered_hard_links,
    }


def render_memory_md(
    scan_report: Dict[str, Any],
    public_files: List[Dict[str, Any]],
    vault_count: int,
) -> str:
    """Render concise Markdown filesystem memory omitting all NSFW items."""
    by_topic: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for item in public_files:
        assert_non_nsfw(item)
        by_topic[str(item.get("topic") or "Unsorted")].append(item)

    public_paths = {item["path"] for item in public_files}
    lines = [
        "# Filesystem Memory",
        "",
        "- **Root:** `%s`" % scan_report["root"],
        "- **Generated:** `%s`" % scan_report["generated_at"],
        "- **Public Files:** %d" % len(public_files),
        "- **Vaulted (NSFW/Private Locked):** %d" % vault_count,
        "- **Total Size (Scanned):** %s (%d bytes)" % (
            _format_bytes(int(scan_report["total_bytes"])),
            int(scan_report["total_bytes"]),
        ),
        "",
        "## Topics & File Descriptions",
    ]
    if by_topic:
        for topic in sorted(by_topic):
            lines.append("### %s" % topic)
            for f in by_topic[topic][:40]:
                enc_tag = " [LOCKED]" if f.get("encrypted") else ""
                lines.append("- `%s` (`%s`%s) — %s" % (
                    f["path"],
                    f["id"],
                    enc_tag,
                    f.get("description") or f.get("category"),
                ))
    else:
        lines.append("- *(none)*")

    lines.extend(["", "## Exact Duplicates (SHA-256)"])
    pub_dupes = [
        g for g in (scan_report.get("duplicates") or [])
        if sum(1 for p in g.get("paths", []) if p in public_paths) > 1
    ]
    if pub_dupes:
        for g in pub_dupes:
            paths = ", ".join("`%s`" % p for p in g["paths"] if p in public_paths)
            lines.append("- %s (`%s…`): %s" % (_format_bytes(int(g["size"])), g["sha256"][:12], paths))
    else:
        lines.append("- *(no exact duplicates found)*")

    lines.extend(["", "## Hard Links (Shared Inode)"])
    pub_hl = [
        hl for hl in (scan_report.get("hard_links") or [])
        if any(p in public_paths for p in hl.get("paths", []))
    ]
    if pub_hl:
        for hl in pub_hl:
            paths = ", ".join("`%s`" % p for p in hl["paths"] if p in public_paths)
            lines.append("- inode `%s`: %s" % (hl["inode"], paths))
    else:
        lines.append("- *(none)*")

    sec_items = [f for f in public_files if f.get("threat_level") in ("medium", "high")]
    if sec_items:
        lines.extend(["", "## Security Warnings"])
        for s in sec_items:
            lines.append("- `%s` [%s]: %s" % (
                s["path"],
                str(s.get("threat_level")).upper(),
                ", ".join(s.get("security_flags") or []),
            ))

    lines.append("")
    return "\n".join(lines)


def write_graph_and_memory(
    scan_report: Dict[str, Any],
    public_files: List[Dict[str, Any]],
    vault_count: int,
    root: Path,
    out_subdir: str = ".aifm",
) -> Tuple[Path, Path]:
    """Write .aifm/graph.json and .aifm/MEMORY.md."""
    resolved_root = Path(root).resolve()
    out_dir = resolved_root / out_subdir
    out_dir.mkdir(parents=True, exist_ok=True)

    graph = build_graph(
        public_files,
        scan_report.get("duplicates") or [],
        scan_report.get("hard_links") or [],
        resolved_root,
    )
    graph_path = out_dir / "graph.json"
    md_path = out_dir / "MEMORY.md"
    graph_path.write_text(json.dumps(graph, indent=2) + "\n", encoding="utf-8")
    md_path.write_text(render_memory_md(scan_report, public_files, vault_count), encoding="utf-8")
    return graph_path, md_path
