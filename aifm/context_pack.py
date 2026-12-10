"""Token-minimized, full-signal context packer (.aifm/AI_CONTEXT.md) for Gemini & Claude."""

import json
from collections import Counter
from pathlib import Path
from typing import Any, Dict, List

from aifm.nsfw_guard import assert_non_nsfw


def estimate_tokens(text: str) -> int:
    """Approximate token count (~4 chars/token)."""
    return max(1, (len(text) + 3) // 4) if text else 0


def _score_file(item: Dict[str, Any], query_terms: List[str]) -> tuple:
    hay = (
        str(item.get("path") or "") + " " +
        str(item.get("topic") or "") + " " +
        str(item.get("description") or "") + " " +
        " ".join(str(t) for t in (item.get("tags") or []))
    ).lower()
    q_hits = sum(1 for q in query_terms if q in hay)
    sec = 2 if item.get("threat_level") == "high" else (1 if item.get("threat_level") == "medium" else 0)
    review = 1 if (item.get("needs_ai_review") or item.get("needs_lookup") or item.get("encrypted")) else 0
    return (-q_hits, -sec, -review, -int(item.get("size") or 0), str(item.get("path") or ""))


def build_context_pack(
    public_files: List[Dict[str, Any]],
    graph: Dict[str, Any],
    learned_rules: List[Dict[str, Any]],
    vault_count: int,
    aifm_dir: Path,
    token_budget: int = 1200,
    query: str = "",
) -> Dict[str, Any]:
    """Generate compact .aifm/AI_CONTEXT.md packing full workspace signal inside budget."""
    for f in public_files:
        assert_non_nsfw(f)

    raw_tokens = estimate_tokens(json.dumps(public_files, separators=(",", ":")))
    topics = Counter(str(f.get("topic") or "Unsorted") for f in public_files)
    cats = Counter(str(f.get("category") or "unknown") for f in public_files)
    sec_warns = sum(1 for f in public_files if f.get("threat_level") in ("medium", "high"))

    # Compute top graph hub IDs by degree
    deg: Counter = Counter()
    for e in (graph.get("edges") or []):
        deg[str(e.get("target") or "")] += 1
    hubs = ", ".join("%s(%d)" % (k, v) for k, v in deg.most_common(5)) or "none"

    lines: List[str] = [
        "# AI-Z Compact Context",
        "Stats: public=%d | Vaulted (locked): %d | security_warn=%d" % (len(public_files), vault_count, sec_warns),
        "Categories: " + (", ".join("%s:%d" % kv for kv in cats.most_common()) or "none"),
        "Topics: " + (", ".join("%s:%d" % kv for kv in topics.most_common()) or "none"),
        "GraphHubs: " + hubs,
    ]
    if learned_rules:
        top_lr = sorted(learned_rules, key=lambda r: -int(r.get("hits", 1)))[:6]
        lr_str = "; ".join("%s->%s(%dx)" % (",".join(r.get("tokens", [])[:3]), r.get("right_label"), r.get("hits", 1)) for r in top_lr)
        lines.append("LearnedRules: " + lr_str)

    lines.append("")
    lines.append("id|path|cat|topic|flags|summary")

    q_terms = [w.strip().lower() for w in (query or "").split() if w.strip()]
    ordered = sorted(public_files, key=lambda it: _score_file(it, q_terms))
    char_budget = max(400, int(token_budget) * 4)
    cur_chars = sum(len(ln) + 1 for ln in lines)
    omitted = 0

    for item in ordered:
        flags = []
        if item.get("encrypted"):
            flags.append("ENC")
        if item.get("threat_level") in ("medium", "high"):
            flags.append("SEC:" + str(item["threat_level"]).upper())
        if item.get("needs_ai_review"):
            flags.append("REVIEW")
        if item.get("needs_lookup"):
            flags.append("LOOKUP")
        if item.get("source") == "learned":
            flags.append("LEARNED")
        if item.get("source") == "user":
            flags.append("USER")

        summary = str(item.get("description") or "").replace("\n", " ").replace("|", "/")[:72]
        row = "%s|%s|%s|%s|%s|%s" % (
            item.get("id", ""),
            item.get("path", ""),
            item.get("category", ""),
            item.get("topic", ""),
            ",".join(flags) or "-",
            summary,
        )
        if cur_chars + len(row) + 1 > char_budget:
            omitted += 1
            continue
        lines.append(row)
        cur_chars += len(row) + 1

    if omitted:
        lines.append("... (+%d more files; refine with --query or read .aifm/graph.json)" % omitted)

    md_text = "\n".join(lines) + "\n"
    d = Path(aifm_dir)
    d.mkdir(parents=True, exist_ok=True)
    out_path = d / "AI_CONTEXT.md"
    out_path.write_text(md_text, encoding="utf-8")

    compact_tokens = estimate_tokens(md_text)
    savings_pct = round(max(0.0, (1.0 - (float(compact_tokens) / float(max(1, raw_tokens)))) * 100.0), 1)
    return {
        "path": str(out_path),
        "markdown": md_text,
        "raw_tokens": raw_tokens,
        "compact_tokens": compact_tokens,
        "savings_pct": savings_pct,
    }
