"""User-first policy engine, lossless plan/apply/undo, vault restore, notes, and lookup queue."""

import fnmatch
import json
import os
import re
import shutil
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from aifm.feedback import record_correction
from aifm.metadata import DEFAULT_TOPIC_RULES
from aifm.nsfw_guard import assert_non_nsfw
from aifm.scanner import sha256_file


def default_policy() -> Dict[str, Any]:
    return {
        "offline_only": True,
        "user_rules_override_ai": True,
        "ui_theme": "scifi",
        "canvas_layout": "horizontal",
        "custom_theme": {
            "bg": "#0b1220",
            "panel": "#121c30",
            "card": "#192640",
            "accent": "#38bdf8",
            "pattern": "dots",
            "glass": "liquid",
            "arrow_style": "liquid",
        },
        "vlm_enabled": True,
        "vlm_model": "moondream",
        "use_apple_vision": True,
        "use_ollama": True,
        "skip_stage4": False,
        "ai_cli_cmd": [],
        "never_touch_globs": [],
        "always_vault_globs": [],
        "allow_non_nsfw": [],
        "topic_rules": dict(DEFAULT_TOPIC_RULES),
        "node_positions": {
            "intake": {"x": 16, "y": 145},
            "scan": {"x": 184, "y": 145},
            "vault": {"x": 356, "y": 42},
            "local_filter": {"x": 356, "y": 240},
            "ai_guide": {"x": 526, "y": 240},
            "shift": {"x": 674, "y": 145},
        },
    }


def load_policy(aifm_dir: Path) -> Dict[str, Any]:
    path = Path(aifm_dir) / "policy.json"
    base = default_policy()
    if path.is_file():
        try:
            loaded = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                base.update(loaded)
        except Exception:
            pass
    return base


def save_policy(aifm_dir: Path, policy: Dict[str, Any]) -> Path:
    d = Path(aifm_dir)
    d.mkdir(parents=True, exist_ok=True)
    path = d / "policy.json"
    path.write_text(json.dumps(policy, indent=2) + "\n", encoding="utf-8")
    return path


def _matches_any(rel_path: str, globs: List[str]) -> bool:
    return any(fnmatch.fnmatch(rel_path, str(g)) for g in (globs or []))


def _safe_segment(value: str, fallback: str = "Unsorted") -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", str(value or "").strip()).strip("._")
    if not cleaned or cleaned in (".", ".."):
        return fallback
    return cleaned


def _resolve_within_root(resolved_root: Path, rel_path: str) -> Path:
    candidate = (resolved_root / rel_path).resolve()
    root_str = str(resolved_root)
    cand_str = str(candidate)
    if cand_str != root_str and not cand_str.startswith(root_str + os.sep):
        raise ValueError("Refusing path outside target root: %s" % rel_path)
    return candidate


def _unique_dest(dest: Path) -> Path:
    if not os.path.lexists(str(dest)):
        return dest
    stem = dest.stem
    suffix = dest.suffix
    parent = dest.parent
    idx = 1
    while True:
        cand = parent / ("%s_%d%s" % (stem, idx, suffix))
        if not os.path.lexists(str(cand)):
            return cand
        idx += 1


def _atomic_write_text(path: Path, text: str) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp.%d" % os.getpid())
    tmp.write_text(text, encoding="utf-8")
    os.replace(str(tmp), str(path))


def _sync_lookup_queue(
    public_files: List[Dict[str, Any]],
    aifm_dir: Path,
) -> List[Dict[str, Any]]:
    q_path = Path(aifm_dir) / "lookup_queue.json"
    existing: Dict[str, Dict[str, Any]] = {}
    if q_path.is_file():
        try:
            raw = json.loads(q_path.read_text(encoding="utf-8"))
            for row in raw.get("items") or []:
                if isinstance(row, dict) and not row.get("nsfw"):
                    existing[str(row["id"])] = row
        except Exception:
            pass

    items: List[Dict[str, Any]] = []
    for f in public_files:
        assert_non_nsfw(f)
        if f.get("threat_level") == "high":
            continue
        if not (f.get("needs_lookup") or f.get("needs_ai_review")):
            continue
        fid = str(f["id"])
        prev = existing.get(fid, {})
        items.append({
            "id": fid,
            "path": f["path"],
            "ext": f.get("ext", ""),
            "magic": f.get("magic", ""),
            "nsfw": False,
            "reason": "needs_lookup" if f.get("needs_lookup") else "needs_ai_review",
            "status": prev.get("status", "pending"),
            "summary": prev.get("summary", ""),
        })

    Path(aifm_dir).mkdir(parents=True, exist_ok=True)
    _atomic_write_text(q_path, json.dumps({"items": items}, indent=2) + "\n")
    return items


def build_plan(
    public_files: List[Dict[str, Any]],
    vaulted_files: List[Dict[str, Any]],
    duplicates: List[Dict[str, Any]],
    policy: Dict[str, Any],
    aifm_dir: Path,
    dedupe: bool = False,
) -> Dict[str, Any]:
    """Build lossless dry-run plan (plus optional --dedupe Trash proposals) and lookup queue."""
    never_globs = list(policy.get("never_touch_globs") or [])
    actions: List[Dict[str, Any]] = []

    trash_sources = set()
    if dedupe:
        public_paths = {f["path"]: f for f in public_files}
        for grp in duplicates or []:
            candidates = sorted(
                p for p in grp.get("paths", [])
                if p in public_paths and not _matches_any(p, never_globs)
            )
            if not candidates:
                continue
            canonical = candidates[0]
            canonical_inode = public_paths[canonical].get("inode")
            seen_inodes = {canonical_inode} if canonical_inode else set()
            for extra in candidates[1:]:
                fobj = public_paths[extra]
                extra_inode = fobj.get("inode")
                # Never trash hard-linked siblings of the canonical copy or duplicate inodes.
                if extra_inode and extra_inode in seen_inodes:
                    continue
                if extra_inode:
                    seen_inodes.add(extra_inode)
                trash_sources.add(extra)
                actions.append({
                    "id": "act_trash_" + str(fobj["id"]),
                    "file_id": fobj["id"],
                    "action": "trash",
                    "source": extra,
                    "dest": "~/.Trash/" + Path(extra).name,
                    "nsfw": False,
                    "reason": "exact duplicate of %s" % canonical,
                    "status": "pending",
                })

    for f in public_files:
        assert_non_nsfw(f)
        src = str(f["path"])
        if src in trash_sources or _matches_any(src, never_globs):
            continue
        if f.get("threat_level") == "high":
            if not src.startswith(".aifm/quarantine-security/"):
                actions.append({
                    "id": "act_quar_" + str(f["id"]),
                    "file_id": f["id"],
                    "action": "quarantine",
                    "source": src,
                    "dest": ".aifm/quarantine-security/%s" % Path(src).name,
                    "nsfw": False,
                    "reason": ",".join(f.get("security_flags") or ["security_risk"]),
                    "status": "pending",
                })
            continue
        cat = _safe_segment(str(f.get("category") or "unknown"), fallback="unknown")
        topic = _safe_segment(str(f.get("topic") or "Unsorted"), fallback="Unsorted")
        dest = "Organized/%s/%s/%s" % (cat, topic, Path(src).name)
        if src == dest:
            continue
        actions.append({
            "id": "act_" + str(f["id"]),
            "file_id": f["id"],
            "action": "organize",
            "source": src,
            "dest": dest,
            "nsfw": False,
            "reason": "topic=%s" % topic,
            "status": "pending",
        })

    for v in vaulted_files:
        src = str(v["path"])
        if _matches_any(src, never_globs) or src.startswith(".aifm/vault-nsfw/"):
            continue
        dest = ".aifm/vault-nsfw/%s" % Path(src).name
        actions.append({
            "id": "act_vault_" + str(v["id"]),
            "file_id": v["id"],
            "action": "vault",
            "source": src,
            "dest": dest,
            "nsfw": True,
            "reason": "local_nsfw_guard",
            "status": "pending",
        })

    lookup_items = _sync_lookup_queue(public_files, aifm_dir)
    plan = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "dedupe": bool(dedupe),
        "actions": actions,
        "lookup_pending_count": sum(1 for i in lookup_items if i["status"] == "pending"),
    }
    Path(aifm_dir).mkdir(parents=True, exist_ok=True)
    _atomic_write_text(Path(aifm_dir) / "plan.json", json.dumps(plan, indent=2) + "\n")
    return plan


def apply_plan(
    root: Path,
    aifm_dir: Path,
    approve_ids: Optional[List[str]] = None,
    approve_all: bool = False,
    trash_dir: Optional[Path] = None,
) -> List[Dict[str, Any]]:
    """Execute ONLY user-approved actions cleanly and record undo history."""
    resolved_root = Path(root).resolve()
    plan_path = Path(aifm_dir) / "plan.json"
    if not plan_path.is_file():
        return []
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    policy = load_policy(aifm_dir)
    never_globs = list(policy.get("never_touch_globs") or [])

    allow_set = set(approve_ids or [])
    executed: List[Dict[str, Any]] = []
    vault_file = Path(aifm_dir) / "vault-nsfw" / "vault.json"
    vault_data = {"items": []}
    if vault_file.is_file():
        try:
            vault_data = json.loads(vault_file.read_text(encoding="utf-8"))
        except Exception:
            pass

    for act in plan.get("actions") or []:
        if act.get("status") == "applied":
            continue
        if not approve_all and act["id"] not in allow_set:
            continue
        src_rel = str(act["source"])
        if _matches_any(src_rel, never_globs):
            continue
        src_abs = resolved_root / src_rel
        if not src_abs.exists():
            continue

        if act["action"] == "trash":
            if trash_dir:
                base_trash = Path(trash_dir)
            elif os.name == "nt":
                base_trash = Path(aifm_dir) / "trash"
            elif os.uname().sysname.lower() == "darwin":
                base_trash = Path.home() / ".Trash"
            else:
                base_trash = Path.home() / ".local" / "share" / "Trash" / "files"
            base_trash.mkdir(parents=True, exist_ok=True)
            dest_abs = _unique_dest(base_trash / src_abs.name)
            dest_rel = str(dest_abs)
        else:
            safe_dest = _resolve_within_root(resolved_root, str(act["dest"]))
            dest_abs = _unique_dest(safe_dest)
            dest_abs.parent.mkdir(parents=True, exist_ok=True)
            if act["action"] == "quarantine":
                try:
                    os.chmod(str(dest_abs.parent), 0o700)
                except OSError:
                    pass
            dest_rel = dest_abs.relative_to(resolved_root).as_posix()

        shutil.move(str(src_abs), str(dest_abs))
        act["status"] = "applied"
        act["dest"] = dest_rel
        executed.append({
            "action_id": act["id"],
            "file_id": act.get("file_id"),
            "action": act["action"],
            "source": src_rel,
            "dest": dest_rel,
            "dest_abs": str(dest_abs),
        })

        if act["action"] == "vault":
            for vrow in vault_data.get("items") or []:
                if vrow.get("id") == act.get("file_id"):
                    vrow.setdefault("original_path", src_rel)
                    vrow["path"] = dest_rel
                    vrow["in_vault"] = True

    plan_path.write_text(json.dumps(plan, indent=2) + "\n", encoding="utf-8")
    if vault_file.is_file():
        vault_file.write_text(json.dumps(vault_data, indent=2) + "\n", encoding="utf-8")
        try:
            os.chmod(str(vault_file), 0o600)
        except OSError:
            pass

    if executed:
        hist_path = Path(aifm_dir) / "history.json"
        history = []
        if hist_path.is_file():
            try:
                history = json.loads(hist_path.read_text(encoding="utf-8"))
            except Exception:
                history = []
        history.append({
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "moves": executed,
        })
        hist_path.write_text(json.dumps(history, indent=2) + "\n", encoding="utf-8")

    return executed


def undo_last_apply(root: Path, aifm_dir: Path) -> List[Dict[str, Any]]:
    """Reverse the most recent apply batch safely without overwriting files."""
    resolved_root = Path(root).resolve()
    hist_path = Path(aifm_dir) / "history.json"
    if not hist_path.is_file():
        return []
    history = json.loads(hist_path.read_text(encoding="utf-8"))
    if not history:
        return []

    last_batch = history.pop()
    restored: List[Dict[str, Any]] = []
    undone_action_ids = set()
    undone_vault_map: Dict[str, str] = {}

    for mv in reversed(last_batch.get("moves") or []):
        dest_abs = Path(mv["dest_abs"]) if mv.get("dest_abs") else (resolved_root / mv["dest"])
        if not dest_abs.exists():
            continue
        safe_orig = _resolve_within_root(resolved_root, str(mv["source"]))
        orig_abs = _unique_dest(safe_orig)
        orig_abs.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(dest_abs), str(orig_abs))
        orig_rel = orig_abs.relative_to(resolved_root).as_posix()
        restored.append({"from": str(dest_abs), "to": orig_rel})
        if mv.get("action_id"):
            undone_action_ids.add(str(mv["action_id"]))
        if mv.get("action") == "vault" and mv.get("file_id"):
            undone_vault_map[str(mv["file_id"])] = orig_rel

    if undone_action_ids:
        plan_path = Path(aifm_dir) / "plan.json"
        if plan_path.is_file():
            try:
                plan = json.loads(plan_path.read_text(encoding="utf-8"))
                for act in plan.get("actions") or []:
                    if str(act.get("id")) in undone_action_ids:
                        act["status"] = "pending"
                plan_path.write_text(json.dumps(plan, indent=2) + "\n", encoding="utf-8")
            except Exception:
                pass

    if undone_vault_map:
        vault_file = Path(aifm_dir) / "vault-nsfw" / "vault.json"
        if vault_file.is_file():
            try:
                vdata = json.loads(vault_file.read_text(encoding="utf-8"))
                for vrow in vdata.get("items") or []:
                    fid = str(vrow.get("id"))
                    if fid in undone_vault_map:
                        vrow["in_vault"] = False
                        vrow["path"] = undone_vault_map[fid]
                vault_file.write_text(json.dumps(vdata, indent=2) + "\n", encoding="utf-8")
                try:
                    os.chmod(str(vault_file), 0o600)
                except OSError:
                    pass
            except Exception:
                pass

    hist_path.write_text(json.dumps(history, indent=2) + "\n", encoding="utf-8")
    return restored


def vault_restore(root: Path, aifm_dir: Path, file_id: str) -> str:
    """Restore a false-positive NSFW file and allowlist it in policy.json."""
    resolved_root = Path(root).resolve()
    vault_file = Path(aifm_dir) / "vault-nsfw" / "vault.json"
    if not vault_file.is_file():
        raise FileNotFoundError("No vault.json found")
    data = json.loads(vault_file.read_text(encoding="utf-8"))
    items = data.get("items") or []

    target = None
    remaining = []
    for row in items:
        if row.get("id") == file_id and target is None:
            target = row
        else:
            remaining.append(row)
    if not target:
        raise KeyError("Vault item not found: %s" % file_id)

    raw_path = str(target["path"])
    orig_rel = str(
        target.get("original_path")
        or (Path(raw_path).name if raw_path.startswith(".aifm/vault-nsfw/") else raw_path)
    )
    cur_abs = resolved_root / raw_path
    dest_rel = orig_rel
    if target.get("in_vault") and cur_abs.exists():
        dest_abs = _unique_dest(resolved_root / orig_rel)
        dest_abs.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(cur_abs), str(dest_abs))
        dest_rel = dest_abs.relative_to(resolved_root).as_posix()

    file_sha = str(target.get("sha256") or "")
    if not file_sha and (resolved_root / dest_rel).is_file():
        try:
            file_sha = sha256_file(resolved_root / dest_rel)
        except OSError:
            file_sha = ""

    vault_file.write_text(json.dumps({"items": remaining}, indent=2) + "\n", encoding="utf-8")
    try:
        os.chmod(str(vault_file), 0o600)
    except OSError:
        pass

    policy = load_policy(aifm_dir)
    allow = set(str(x) for x in (policy.get("allow_non_nsfw") or []))
    allow.add(dest_rel)
    if file_sha:
        allow.add(file_sha)
    policy["allow_non_nsfw"] = sorted(allow)
    save_policy(aifm_dir, policy)
    record_correction(
        aifm_dir,
        {"id": file_id, "path": dest_rel, "ext": Path(dest_rel).suffix, "tags": []},
        wrong_label="nsfw",
        right_label="safe",
        correction_type="nsfw_false_positive",
        note="Restored from vault via vault_restore",
    )
    return dest_rel


def manage_lookup(
    aifm_dir: Path,
    action: str,
    file_id: Optional[str] = None,
    summary: str = "",
) -> List[Dict[str, Any]]:
    """Manage non-NSFW-only lookup approvals and recorded summaries (zero HTTP)."""
    q_path = Path(aifm_dir) / "lookup_queue.json"
    if not q_path.is_file():
        return []
    try:
        data = json.loads(q_path.read_text(encoding="utf-8"))
    except Exception:
        if action == "list":
            return []
        raise
    items = data.get("items") or []

    if action == "list":
        return [row for row in items if not row.get("nsfw")]

    if not file_id:
        raise ValueError("file_id is required for action=%s" % action)

    found = False
    for row in items:
        if row.get("id") == file_id:
            assert_non_nsfw(row)
            found = True
            if action == "approve":
                row["status"] = "approved"
            elif action == "deny":
                row["status"] = "denied"
            elif action == "record":
                if row.get("status") != "approved":
                    raise PermissionError("Cannot record lookup before explicit user approval")
                row["status"] = "recorded"
                row["summary"] = str(summary)
            else:
                raise ValueError("Unknown lookup action: %s" % action)
            break

    if not found:
        raise KeyError("Lookup item not found: %s" % file_id)

    _atomic_write_text(q_path, json.dumps({"items": items}, indent=2) + "\n")
    return [row for row in items if not row.get("nsfw")]


def manage_user_note(
    aifm_dir: Path,
    action: str,
    file_id: str,
    description: Optional[str] = None,
    topic: Optional[str] = None,
    tags: Optional[List[str]] = None,
    confirmed: bool = False,
) -> Dict[str, Any]:
    """Add, edit, or delete user-authored file notes (editing/deleting requires permission)."""
    d = Path(aifm_dir)
    d.mkdir(parents=True, exist_ok=True)
    notes_path = d / "user_notes.json"
    notes: Dict[str, Any] = {}
    if notes_path.is_file():
        try:
            loaded = json.loads(notes_path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                notes = loaded
        except Exception:
            pass

    if action == "delete":
        if not confirmed:
            raise PermissionError("Deleting user file note requires explicit confirmation")
        notes.pop(file_id, None)
    elif action in ("add", "edit"):
        if file_id in notes and not confirmed:
            raise PermissionError("Overwriting/editing existing user file note requires confirmation")
        entry = dict(notes.get(file_id) or {})
        if description is not None:
            entry["description"] = str(description)
        if topic is not None:
            entry["topic"] = str(topic)
        if tags is not None:
            entry["tags"] = [str(t).strip().lower() for t in tags if str(t).strip()]
        notes[file_id] = entry
    else:
        raise ValueError("Unknown note action: %s" % action)

    notes_path.write_text(json.dumps(notes, indent=2) + "\n", encoding="utf-8")
    return notes


def run_ai_cli(
    cmd: List[str],
    cwd: Path,
    stop_event: Any = None,
    timeout: int = 120,
) -> Dict[str, Any]:
    """Run user-configured local AI CLI subprocess with cooperative Stop/Cancel."""
    if not cmd:
        return {"cancelled": False, "returncode": 0, "stdout": "", "stderr": ""}
    proc = subprocess.Popen(
        list(cmd),
        cwd=str(cwd),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        universal_newlines=True,
    )
    deadline = time.monotonic() + timeout
    while proc.poll() is None:
        if stop_event is not None and stop_event.is_set():
            proc.terminate()
            try:
                proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=2)
            for stream in (proc.stdout, proc.stderr):
                if stream:
                    stream.close()
            return {"cancelled": True, "returncode": proc.returncode, "stdout": "", "stderr": "Cancelled by user"}
        if time.monotonic() > deadline:
            proc.kill()
            proc.wait(timeout=2)
            for stream in (proc.stdout, proc.stderr):
                if stream:
                    stream.close()
            return {"cancelled": False, "returncode": -1, "stdout": "", "stderr": "Timed out"}
        time.sleep(0.05)

    out, err = proc.communicate()
    return {"cancelled": False, "returncode": proc.returncode, "stdout": out, "stderr": err}
