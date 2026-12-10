"""Hard-enforced local NSFW sensitivity guard, 0700 vault index, and UI sanitizer."""

import fnmatch
import json
import os
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from aifm.scanner import sha256_file

DEFAULT_NSFW_KEYWORDS = (
    "nsfw",
    "xxx",
    "porn",
    "erotic",
    "nudity",
    "explicit_adult",
)


def classify_nsfw(item: Dict[str, Any], policy: Optional[Dict[str, Any]] = None) -> bool:
    """Return True if an item matches user vault rules, keywords, or local VLM risk."""
    cfg = policy or {}
    rel_path = str(item.get("path") or "")
    sha = str(item.get("sha256") or "")

    allow_list = {str(x) for x in (cfg.get("allow_non_nsfw") or [])}
    if rel_path in allow_list or (sha and sha in allow_list):
        return False

    if item.get("vlm_nsfw_risk"):
        return True

    for pat in cfg.get("always_vault_globs") or []:
        if fnmatch.fnmatch(rel_path, str(pat)):
            return True

    keywords = [str(k).lower() for k in (cfg.get("nsfw_keywords") or DEFAULT_NSFW_KEYWORDS)]
    haystack = " ".join(
        [rel_path.lower()] + [str(t).lower() for t in (item.get("tags") or [])]
    )
    return any(kw in haystack for kw in keywords if kw)


def assert_non_nsfw(item: Dict[str, Any]) -> None:
    """Hard guard blocking NSFW items from graph, lookup, blueprint, or browser output."""
    if item.get("nsfw"):
        raise PermissionError(
            "Blocked access to NSFW/vaulted item: %s" % item.get("id", "<unknown>")
        )


def apply_nsfw_guard(
    files: List[Dict[str, Any]],
    aifm_dir: Path,
    policy: Optional[Dict[str, Any]] = None,
    root: Optional[Path] = None,
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Split enriched files into public vs vaulted lists and preserve in_vault records."""
    aifm_path = Path(aifm_dir)
    vault_dir = aifm_path / "vault-nsfw"
    vault_dir.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(str(vault_dir), 0o700)
    except OSError:
        pass

    vault_file = vault_dir / "vault.json"
    preserved: List[Dict[str, Any]] = []
    preserved_ids = set()
    base_root = Path(root).resolve() if root else aifm_path.parent.resolve()
    if vault_file.is_file():
        try:
            old_items = json.loads(vault_file.read_text(encoding="utf-8")).get("items") or []
            for row in old_items:
                if not isinstance(row, dict) or not row.get("in_vault"):
                    continue
                rel = str(row.get("path") or "")
                cand = base_root / rel if rel else (vault_dir / Path(rel).name)
                if cand.is_file():
                    rec = dict(row)
                    rec["nsfw"] = True
                    preserved.append(rec)
                    preserved_ids.add(str(rec.get("id")))
        except Exception:
            pass

    public: List[Dict[str, Any]] = []
    vaulted: List[Dict[str, Any]] = list(preserved)
    for base in files:
        item = dict(base)
        flagged = classify_nsfw(item, policy)
        item["nsfw"] = flagged
        if flagged:
            if not item.get("sha256") and root is not None:
                try:
                    item["sha256"] = sha256_file(base_root / str(item["path"]))
                except OSError:
                    pass
            item.setdefault("original_path", item["path"])
            if item["id"] not in preserved_ids:
                vaulted.append(item)
        else:
            public.append(item)

    vault_records = []
    for v in vaulted:
        if v.get("in_vault"):
            vault_records.append({k: val for k, val in v.items() if k != "nsfw"})
        else:
            vault_records.append({
                "id": v["id"],
                "path": v["path"],
                "original_path": v.get("original_path") or v["path"],
                "size": v.get("size", 0),
                "sha256": v.get("sha256", ""),
                "in_vault": str(v.get("path", "")).startswith(".aifm/vault-nsfw/"),
                "reason": "local_nsfw_guard",
            })
    vault_file.write_text(json.dumps({"items": vault_records}, indent=2) + "\n", encoding="utf-8")
    try:
        os.chmod(str(vault_file), 0o600)
    except OSError:
        pass

    return public, vaulted


def sanitize_for_ui(payload: Dict[str, Any]) -> Dict[str, Any]:
    """Strip every NSFW item and private vault list before sending any data to UI."""
    clean = dict(payload)
    vault_items = clean.pop("vault_items", None)
    locked_count = int(clean.get("vault_locked_count") or 0)

    for key in ("files", "plan", "lookup_queue"):
        entries = clean.get(key)
        if not isinstance(entries, list):
            continue
        kept = []
        nsfw_seen = 0
        for row in entries:
            if isinstance(row, dict) and row.get("nsfw"):
                nsfw_seen += 1
            else:
                kept.append(row)
        clean[key] = kept
        if key == "files":
            locked_count = max(locked_count, nsfw_seen)

    if isinstance(vault_items, list):
        locked_count = max(locked_count, len(vault_items))

    clean["vault_locked_count"] = locked_count
    return clean
