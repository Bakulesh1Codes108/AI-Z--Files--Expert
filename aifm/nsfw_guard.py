"""Hard-enforced local NSFW sensitivity guard, 0700 vault index, and UI sanitizer."""

import fnmatch
import json
import os
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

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
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Split enriched files into public vs vaulted lists and persist 0600 vault.json."""
    vault_dir = Path(aifm_dir) / "vault-nsfw"
    vault_dir.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(str(vault_dir), 0o700)
    except OSError:
        pass

    public: List[Dict[str, Any]] = []
    vaulted: List[Dict[str, Any]] = []
    for base in files:
        item = dict(base)
        flagged = classify_nsfw(item, policy)
        item["nsfw"] = flagged
        if flagged:
            vaulted.append(item)
        else:
            public.append(item)

    vault_file = vault_dir / "vault.json"
    vault_records = [
        {
            "id": v["id"],
            "path": v["path"],
            "size": v.get("size", 0),
            "sha256": v.get("sha256", ""),
            "in_vault": str(v.get("path", "")).startswith(".aifm/vault-nsfw/"),
            "reason": "local_nsfw_guard",
        }
        for v in vaulted
    ]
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
