"""Goal-oriented production blueprint (documentary / course / report) for Gemini & Claude."""

import json
from collections import defaultdict
from pathlib import Path
from typing import Any, Dict, List, Tuple

from aifm.nsfw_guard import assert_non_nsfw


def generate_blueprint(
    goal: str,
    public_files: List[Dict[str, Any]],
    graph: Dict[str, Any],
    aifm_dir: Path,
) -> Tuple[Path, Path]:
    """Generate .aifm/blueprint.json and .aifm/BLUEPRINT.md strictly from non-NSFW files."""
    clean_goal = (goal or "report").strip().lower()
    by_topic: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    total_video_sec = 0.0
    video_clips: List[str] = []
    image_edits: List[str] = []

    for item in public_files:
        assert_non_nsfw(item)
        if item.get("threat_level") == "high":
            continue
        by_topic[str(item.get("topic") or "Unsorted")].append(item)
        cat = str(item.get("category") or "")
        if cat == "audio_video":
            vid = item.get("video") or {}
            total_video_sec += float(vid.get("duration_sec") or 0.0)
            video_clips.append(str(item["path"]))
        elif cat == "images":
            src = str(item["path"])
            safe_name = Path(src).stem + "_1080p.jpg"
            image_edits.append(
                'sips -Z 1920 -s format jpeg "%s" --out ".aifm/renders/slides/%s"'
                % (src, safe_name)
            )

    chapters: List[Dict[str, Any]] = []
    for idx, topic in enumerate(sorted(by_topic), 1):
        items = sorted(by_topic[topic], key=lambda x: (str(x.get("mtime") or ""), str(x["path"])))
        chapters.append({
            "index": idx,
            "title": "%s — %s" % (clean_goal.title(), topic),
            "topic": topic,
            "assets": [
                {
                    "id": it["id"],
                    "path": it["path"],
                    "category": it.get("category"),
                    "description": it.get("description", ""),
                }
                for it in items
            ],
        })

    concat_cmd = (
        "mkdir -p .aifm/renders && "
        "ffmpeg -f concat -safe 0 -i .aifm/concat_list.txt -c:v libx264 -pix_fmt yuv420p "
        '".aifm/renders/%s_draft.mp4"'
        % clean_goal.replace(" ", "_")
    )
    if not video_clips and not image_edits:
        concat_cmd = "# No non-NSFW video or image assets available to stitch."

    blueprint = {
        "goal": clean_goal,
        "chapters": chapters,
        "total_assets": len(public_files),
        "total_video_sec": round(total_video_sec, 2),
        "image_edit_suggestions": image_edits,
        "joint_video_command": concat_cmd,
        "graph_node_count": len(graph.get("nodes") or []),
        "requires_user_approval": True,
    }

    out_dir = Path(aifm_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    bp_json = out_dir / "blueprint.json"
    bp_md = out_dir / "BLUEPRINT.md"
    bp_json.write_text(json.dumps(blueprint, indent=2) + "\n", encoding="utf-8")

    md_lines = [
        "# Production Blueprint (%s)" % clean_goal.title(),
        "",
        "- **Total Public Assets:** %d" % len(public_files),
        "- **Total Video Runtime:** %.1fs" % total_video_sec,
        "- **Approval Required:** Run suggested `sips`/`ffmpeg` edits only after explicit user permission.",
        "",
        "## Chapters / Modules",
    ]
    for ch in chapters:
        md_lines.append("### %d. %s" % (ch["index"], ch["title"]))
        for asset in ch["assets"]:
            md_lines.append("- `%s` (`%s`) — %s" % (asset["path"], asset["category"], asset["description"]))
    md_lines.extend(["", "## Suggested Non-Destructive Image Prep"])
    if image_edits:
        md_lines.extend("- `%s`" % cmd for cmd in image_edits[:20])
    else:
        md_lines.append("- *(none)*")
    md_lines.extend([
        "",
        "## Proposed Joint Video Render Command (Requires User Approval)",
        "```bash",
        concat_cmd,
        "```",
        "",
    ])
    bp_md.write_text("\n".join(md_lines), encoding="utf-8")
    return bp_json, bp_md
