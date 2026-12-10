"""Offline-first file/folder organizer, auto-suggestions, and gibberish-tolerant command interpreter."""

import difflib
import json
import os
import re
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from aifm.nsfw_guard import assert_non_nsfw
from aifm.permissions import _matches_any, _resolve_within_root, _unique_dest, load_policy

_VERB_ALIASES: Dict[str, str] = {
    "kepp": "keep", "kep": "keep", "sav": "keep", "save": "keep", "retain": "keep",
    "creat": "create", "creta": "create", "crate": "create", "creatt": "create",
    "mk": "create", "mke": "create", "mak": "create", "make": "create", "add": "create", "nw": "new",
    "mov": "move", "mv": "move", "mve": "move", "put": "move", "shft": "move", "shift": "move",
    "plc": "move", "place": "move", "transfer": "move", "send": "move", "sort": "organize",
    "org": "organize", "organse": "organize", "orgnize": "organize", "organis": "organize",
    "orgnse": "organize", "grp": "group", "group": "group", "clster": "group", "bundl": "group",
    "fldr": "folder", "foldr": "folder", "flder": "folder", "fld": "folder", "dir": "folder", "dr": "folder",
    "fil": "file", "fole": "file", "fle": "file", "fl": "file", "fles": "files", "fils": "files",
    "pics": "images", "pic": "images", "imgs": "images", "img": "images", "phto": "images", "photos": "images",
    "vid": "videos", "vids": "videos", "vdo": "videos", "vdos": "videos", "movs": "videos", "clips": "videos",
    "meda": "media", "med": "media", "mda": "media", "docs": "docs", "doc": "docs",
    "al": "all", "evry": "all", "every": "all", "thse": "these", "in": "into", "to": "into", "insd": "into",
    "sumry": "summary", "sumary": "summary", "summ": "summary", "indx": "index", "nts": "notes", "nt": "note",
    "ask": "confirm", "prmpt": "confirm", "permsn": "permission", "wth": "with", "nd": "and", "n": "and",
}

_STOP_WORDS = frozenset({
    "keep", "create", "new", "move", "organize", "group", "folder", "file", "files",
    "into", "from", "with", "and", "the", "this", "that", "these", "please", "pls",
    "can", "you", "all", "confirm", "permission", "ask", "me", "for", "of", "on", "my",
    "images", "videos", "media", "docs", "note", "notes", "summary", "index", "make", "put",
})

_MEDIA_CATS = frozenset({"images", "audio_video"})


def safe_rel_path(rel_path: str) -> str:
    cleaned = str(rel_path or "").strip().replace("\\", "/").lstrip("/")
    parts = []
    for seg in cleaned.split("/"):
        s = re.sub(r"[^A-Za-z0-9._ -]+", "_", seg).strip(" .")
        if not s or s in (".", ".."):
            continue
        if s == ".aifm":
            raise ValueError("Refusing to write inside protected .aifm metadata directory")
        parts.append(s)
    if not parts:
        raise ValueError("Empty or unsafe target path: %r" % rel_path)
    return "/".join(parts)


def _normalize_tokens(raw_text: str) -> Tuple[List[str], List[Dict[str, str]]]:
    raw_tokens = re.findall(r"[A-Za-z0-9._-]+", (raw_text or "").lower())
    known_vocab = sorted(set(list(_VERB_ALIASES.values()) + list(_STOP_WORDS)))
    normalized: List[str] = []
    corrections: List[Dict[str, str]] = []
    for tok in raw_tokens:
        if tok in _VERB_ALIASES:
            mapped = _VERB_ALIASES[tok]
            if mapped != tok:
                corrections.append({"from": tok, "to": mapped})
            normalized.append(mapped)
        elif "." in tok or len(tok) <= 2 or tok in known_vocab:
            normalized.append(tok)
        else:
            close = difflib.get_close_matches(tok, known_vocab, n=1, cutoff=0.76)
            if close:
                corrections.append({"from": tok, "to": close[0]})
                normalized.append(close[0])
            else:
                normalized.append(tok)
    return normalized, corrections


def _file_keywords(item: Dict[str, Any]) -> List[str]:
    rel = str(item.get("path") or "")
    parts = re.findall(r"[a-z0-9]+", rel.lower())
    topic_parts = re.findall(r"[a-z0-9]+", str(item.get("topic") or "").lower())
    tag_parts = [str(t).lower() for t in (item.get("tags") or []) if len(str(t)) >= 2]
    desc_parts = re.findall(r"[a-z0-9]+", str(item.get("description") or "").lower())[:8]
    return list(dict.fromkeys(parts + topic_parts + tag_parts + desc_parts))


def _match_existing_files(
    tokens: List[str],
    public_files: List[Dict[str, Any]],
) -> Tuple[List[Dict[str, Any]], List[Dict[str, str]]]:
    """Match noisy user tokens against actual non-NSFW files using exact + fuzzy similarity."""
    query_terms = [t for t in tokens if t not in _STOP_WORDS and len(t) >= 3]
    want_images = "images" in tokens or "media" in tokens
    want_videos = "videos" in tokens or "media" in tokens
    want_docs = "docs" in tokens
    want_all = "all" in tokens and not query_terms

    matched: List[Dict[str, Any]] = []
    token_fixes: List[Dict[str, str]] = []

    vocab_map: Dict[str, str] = {}
    for item in public_files:
        assert_non_nsfw(item)
        for kw in _file_keywords(item):
            vocab_map.setdefault(kw, kw)
    vocab_keys = list(vocab_map.keys())

    expanded_terms: List[str] = []
    for qt in query_terms:
        expanded_terms.append(qt)
        close = difflib.get_close_matches(qt, vocab_keys, n=2, cutoff=0.66)
        for c in close:
            if c != qt:
                token_fixes.append({"from": qt, "to": c})
            expanded_terms.append(c)

    for item in public_files:
        cat = str(item.get("category") or "")
        kws = _file_keywords(item)
        rel_low = str(item.get("path") or "").lower()

        if (want_images and cat == "images") or (want_videos and cat == "audio_video") or (want_docs and cat == "docs"):
            cat_ok = True
        elif not want_images and not want_videos and not want_docs:
            cat_ok = True
        else:
            cat_ok = False

        if not cat_ok:
            continue

        if want_all or ((want_images or want_videos or want_docs) and not query_terms):
            matched.append(item)
            continue

        hit = False
        for term in expanded_terms:
            if term in rel_low or any(term in kw or kw in term for kw in kws if len(term) >= 3):
                hit = True
                break
        if hit:
            matched.append(item)

    return matched, token_fixes


def generate_file_suggestions(public_files: List[Dict[str, Any]], root: Path) -> List[Dict[str, Any]]:
    """Build actionable, permission-gated suggestions grounded in existing files."""
    suggestions: List[Dict[str, Any]] = []
    by_topic: Dict[str, List[Dict[str, Any]]] = {}
    media_root_files: List[Dict[str, Any]] = []

    for item in public_files:
        assert_non_nsfw(item)
        if item.get("threat_level") in ("medium", "high"):
            continue
        topic = str(item.get("topic") or "General")
        by_topic.setdefault(topic, []).append(item)
        if "/" not in str(item.get("path") or "") and item.get("category") in _MEDIA_CATS:
            media_root_files.append(item)

    idx = 1
    for topic, items in sorted(by_topic.items(), key=lambda kv: (-len(kv[1]), kv[0])):
        unfiled = [f for f in items if not str(f.get("path") or "").startswith(topic + "/")]
        if not unfiled:
            continue
        folder_name = re.sub(r"[^A-Za-z0-9._-]+", "-", topic).strip("-") or "Organized"
        ops: List[Dict[str, Any]] = [{"op": "mkdir", "dest": folder_name}]
        for f in unfiled[:20]:
            fname = Path(str(f["path"])).name
            ops.append({"op": "move", "file_id": f.get("id"), "source": f["path"], "dest": "%s/%s" % (folder_name, fname)})

        summary_lines = ["# %s Index\n" % folder_name, "Auto-organized %d files:\n" % len(unfiled)]
        for f in unfiled[:25]:
            summary_lines.append("- `%s` (%s) — %s" % (Path(str(f["path"])).name, f.get("category", "file"), f.get("description", "")))
        ops.append({
            "op": "create_file",
            "dest": "%s/README_INDEX.md" % folder_name,
            "content": "\n".join(summary_lines) + "\n",
        })
        suggestions.append({
            "id": "sug_%d" % idx,
            "title": "Keep %d %s file(s) in %s/ + create README_INDEX.md" % (len(unfiled), topic, folder_name),
            "reason": "Groups matching files into one container folder and saves a ready-made summary file.",
            "files": [f["path"] for f in unfiled[:10]],
            "operations": ops,
        })
        idx += 1
        if idx > 4:
            break

    if len(media_root_files) >= 2:
        ops_media: List[Dict[str, Any]] = [{"op": "mkdir", "dest": "Media_Vault_Clean"}]
        for f in media_root_files[:25]:
            ops_media.append({
                "op": "move",
                "file_id": f.get("id"),
                "source": f["path"],
                "dest": "Media_Vault_Clean/%s" % Path(str(f["path"])).name,
            })
        suggestions.append({
            "id": "sug_%d" % idx,
            "title": "Keep all %d root media files inside Media_Vault_Clean/" % len(media_root_files),
            "reason": "Separates mixed photos and videos cleanly away from root documents and code.",
            "files": [f["path"] for f in media_root_files[:10]],
            "operations": ops_media,
        })

    return suggestions


def build_autocomplete_hints(public_files: List[Dict[str, Any]]) -> List[str]:
    """Return clickable prompt starters referencing actual existing file names and topics."""
    hints: List[str] = []
    topics = []
    names = []
    for item in public_files:
        assert_non_nsfw(item)
        t = str(item.get("topic") or "")
        if t and t not in topics and t not in ("General", "Photos-Unsorted"):
            topics.append(t)
        nm = Path(str(item.get("path") or "")).stem
        if nm and nm not in names:
            names.append(nm)
    for t in topics[:3]:
        hints.append("Keep all %s files in folder %s" % (t, t))
    if names:
        hints.append("Create file %s_notes.md with summary" % names[0])
    hints.append("Keep all media files in folder Media_Bundle and create index.md")
    return hints


def interpret_organizer_command(
    raw_text: str,
    public_files: List[Dict[str, Any]],
    root: Path,
) -> Dict[str, Any]:
    """Translate noisy/gibberish user commands into clear English + previewed operations."""
    tokens, verb_fixes = _normalize_tokens(raw_text)
    matched, file_fixes = _match_existing_files(tokens, public_files)
    all_fixes = verb_fixes + file_fixes

    # Detect explicit filename requested to create (e.g. summary.md, notes.txt)
    explicit_files = [t for t in re.findall(r"[A-Za-z0-9._-]+\.(?:md|txt|json|csv)", raw_text or "")]
    want_create_file = bool(explicit_files) or ("create" in tokens and ("file" in tokens or "summary" in tokens or "note" in tokens or "index" in tokens))
    want_mkdir = "folder" in tokens or "group" in tokens or "organize" in tokens or "keep" in tokens or "move" in tokens

    # Extract target folder name if spoken after into/folder/create
    folder_target = ""
    for i, tok in enumerate(tokens):
        if tok in ("into", "folder") and i + 1 < len(tokens):
            cand = tokens[i + 1]
            if cand == "new" and i + 2 < len(tokens):
                cand = tokens[i + 2]
            if cand not in _STOP_WORDS and "." not in cand:
                folder_target = cand
                break

    if not folder_target:
        if matched and matched[0].get("topic"):
            folder_target = str(matched[0]["topic"])
        elif explicit_files:
            folder_target = ""
        else:
            folder_target = "Organized_Files"

    clean_folder = re.sub(r"[^A-Za-z0-9._-]+", "_", folder_target).strip("_") if folder_target else ""
    if clean_folder:
        clean_folder = clean_folder[:1].upper() + clean_folder[1:]

    ops: List[Dict[str, Any]] = []
    summary_parts: List[str] = []

    if want_mkdir and clean_folder:
        ops.append({"op": "mkdir", "dest": clean_folder})
        summary_parts.append('Create/ensure folder "%s/"' % clean_folder)

    if matched and clean_folder and ("keep" in tokens or "move" in tokens or "organize" in tokens or "group" in tokens):
        for f in matched[:30]:
            src = str(f["path"])
            dest = "%s/%s" % (clean_folder, Path(src).name)
            if src != dest:
                ops.append({"op": "move", "file_id": f.get("id"), "source": src, "dest": dest})
        move_cnt = sum(1 for o in ops if o["op"] == "move")
        if move_cnt:
            summary_parts.append("move %d matched file(s) into %s/" % (move_cnt, clean_folder))

    if want_create_file:
        fname = explicit_files[0] if explicit_files else "summary_notes.md"
        dest_file = ("%s/%s" % (clean_folder, fname)) if clean_folder else fname
        lines = ["# %s\n" % Path(fname).stem, "User instruction: %s\n" % (raw_text or "").strip()]
        if matched:
            lines.append("## Referenced Files (%d)\n" % len(matched))
            for f in matched[:25]:
                lines.append("- `%s` (%s • %s) — %s" % (f["path"], f.get("category", ""), f.get("topic", ""), f.get("description", "")))
        ops.append({"op": "create_file", "dest": dest_file, "content": "\n".join(lines) + "\n"})
        summary_parts.append('create file "%s"' % dest_file)

    if not summary_parts:
        sugs = generate_file_suggestions(public_files, root)
        if sugs:
            ops = list(sugs[0]["operations"])
            summary_parts.append(sugs[0]["title"])
        else:
            summary_parts.append("No direct file operations matched — choose a suggestion or name a file/folder.")

    formatted = "Understood command: " + "; ".join(summary_parts) + ". Permission required before applying."
    return {
        "raw_text": raw_text,
        "formatted_command": formatted,
        "corrected_terms": all_fixes,
        "matched_files": [{"id": f.get("id"), "path": f.get("path"), "topic": f.get("topic")} for f in matched[:20]],
        "proposed_operations": ops,
        "requires_permission": True,
        "autocomplete_hints": build_autocomplete_hints(public_files),
    }


def execute_organizer_operations(
    root: Path,
    aifm_dir: Path,
    operations: List[Dict[str, Any]],
    approved: bool = False,
) -> Dict[str, Any]:
    """Execute user-approved folder creations, file creations, and file moves safely + log for undo."""
    if not approved:
        raise PermissionError("Explicit user permission (approved=True) is required before modifying or creating files.")

    resolved_root = Path(root).resolve()
    policy = load_policy(aifm_dir)
    never_globs = list(policy.get("never_touch_globs") or [])

    created_dirs: List[str] = []
    created_files: List[str] = []
    moved: List[Dict[str, Any]] = []

    for op in operations or []:
        kind = str(op.get("op") or "")
        if kind == "mkdir":
            safe_rel = safe_rel_path(str(op.get("dest") or ""))
            dest_abs = _resolve_within_root(resolved_root, safe_rel)
            dest_abs.mkdir(parents=True, exist_ok=True)
            created_dirs.append(dest_abs.relative_to(resolved_root).as_posix())
        elif kind == "create_file":
            safe_rel = safe_rel_path(str(op.get("dest") or ""))
            dest_abs = _unique_dest(_resolve_within_root(resolved_root, safe_rel))
            dest_abs.parent.mkdir(parents=True, exist_ok=True)
            content = str(op.get("content") or "")
            dest_abs.write_text(content, encoding="utf-8")
            created_files.append(dest_abs.relative_to(resolved_root).as_posix())
        elif kind == "move":
            src_rel = safe_rel_path(str(op.get("source") or ""))
            if _matches_any(src_rel, never_globs):
                continue
            src_abs = _resolve_within_root(resolved_root, src_rel)
            if not src_abs.exists():
                continue
            dest_rel_raw = safe_rel_path(str(op.get("dest") or ""))
            dest_abs = _unique_dest(_resolve_within_root(resolved_root, dest_rel_raw))
            dest_abs.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(src_abs), str(dest_abs))
            moved.append({
                "action_id": "org_%d" % (len(moved) + 1),
                "file_id": op.get("file_id"),
                "action": "move",
                "source": src_rel,
                "dest": dest_abs.relative_to(resolved_root).as_posix(),
                "dest_abs": str(dest_abs),
            })
        else:
            raise ValueError("Unsupported organizer operation: %s" % kind)

    if moved:
        hist_path = Path(aifm_dir) / "history.json"
        history = []
        if hist_path.is_file():
            try:
                history = json.loads(hist_path.read_text(encoding="utf-8"))
            except Exception:
                history = []
        history.append({"timestamp": datetime.now(timezone.utc).isoformat(), "moves": moved})
        Path(aifm_dir).mkdir(parents=True, exist_ok=True)
        hist_path.write_text(json.dumps(history, indent=2) + "\n", encoding="utf-8")

    return {"created_dirs": created_dirs, "created_files": created_files, "moved": moved}
