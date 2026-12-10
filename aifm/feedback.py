"""Vanna-style self-improving correction memory (.aifm/learned_rules.json)."""

import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

STOP_TOKENS = frozenset({
    "img", "dsc", "vid", "mov", "pxl", "photo", "image", "video",
    "file", "copy", "the", "and", "for", "with", "jpg", "jpeg",
    "png", "bmp", "mp4", "txt", "pdf", "doc", "docx", "zip",
})
TOKEN_RE = re.compile(r"[a-zA-Z]{3,}")


def extract_signal_tokens(item: Dict[str, Any]) -> List[str]:
    """Extract normalized non-generic tokens from path stem and tags."""
    stem = Path(str(item.get("path") or "")).stem.lower()
    raw_tokens = TOKEN_RE.findall(stem)
    for t in item.get("tags") or []:
        raw_tokens.extend(TOKEN_RE.findall(str(t).lower()))
    cleaned = []
    seen = set()
    for tok in raw_tokens:
        if tok in STOP_TOKENS or tok in seen:
            continue
        seen.add(tok)
        cleaned.append(tok)
    return sorted(cleaned)[:12]


def load_learned_rules(aifm_dir: Path) -> List[Dict[str, Any]]:
    path = Path(aifm_dir) / "learned_rules.json"
    if not path.is_file():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        rules = data.get("rules") if isinstance(data, dict) else data
        return rules if isinstance(rules, list) else []
    except Exception:
        return []


def record_correction(
    aifm_dir: Path,
    item: Dict[str, Any],
    wrong_label: str,
    right_label: str,
    correction_type: str = "topic",
    note: str = "",
) -> Dict[str, Any]:
    """Store a user correction exemplar so future scans avoid repeating the mistake."""
    d = Path(aifm_dir)
    d.mkdir(parents=True, exist_ok=True)
    tokens = extract_signal_tokens(item)
    ext = str(item.get("ext") or "").lower()
    sig = "%s|%s|%s|%s" % (correction_type, right_label, ext, ",".join(tokens))
    rule_id = "lr_" + hashlib.sha256(sig.encode("utf-8")).hexdigest()[:10]

    rules = load_learned_rules(d)
    now = datetime.now(timezone.utc).isoformat()
    for r in rules:
        if r.get("id") == rule_id:
            r["hits"] = int(r.get("hits", 1)) + 1
            r["updated_at"] = now
            if note:
                r["note"] = note
            (d / "learned_rules.json").write_text(json.dumps({"rules": rules}, indent=2) + "\n", encoding="utf-8")
            return r

    new_rule = {
        "id": rule_id,
        "correction_type": correction_type,
        "wrong_label": str(wrong_label),
        "right_label": str(right_label),
        "ext": ext,
        "tokens": tokens,
        "note": str(note),
        "hits": 1,
        "updated_at": now,
    }
    rules.append(new_rule)
    (d / "learned_rules.json").write_text(json.dumps({"rules": rules}, indent=2) + "\n", encoding="utf-8")
    return new_rule


def predict_from_learned(
    item: Dict[str, Any],
    rules: List[Dict[str, Any]],
    correction_type: str = "topic",
) -> Optional[Dict[str, Any]]:
    """Return best matching learned correction rule for an item, if confident."""
    if not rules:
        return None
    item_tokens = set(extract_signal_tokens(item))
    item_ext = str(item.get("ext") or "").lower()
    best_rule = None
    best_score = 0.0

    for r in rules:
        if r.get("correction_type") != correction_type:
            continue
        r_tokens = set(r.get("tokens") or [])
        if not r_tokens:
            continue
        overlap = len(item_tokens & r_tokens)
        if overlap == 0:
            continue
        ratio = float(overlap) / float(len(r_tokens))
        ext_bonus = 0.15 if (r.get("ext") and r.get("ext") == item_ext) else 0.0
        hits_bonus = min(0.3, 0.05 * int(r.get("hits", 1)))
        score = ratio + ext_bonus + hits_bonus
        if (overlap >= 2 or ratio >= 0.45) and score > best_score:
            best_score = score
            best_rule = r

    return best_rule
