"""User-first policy engine, lossless plan/apply/undo, vault restore, notes, and lookup queue."""

import fnmatch
import json
import os
import shutil
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from aifm.metadata import DEFAULT_TOPIC_RULES
from aifm.nsfw_guard import assert_non_nsfw


def default_policy() -> Dict[str, Any]:
    return {
        "offline_only": True,
        "user_rules_override_ai": True,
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
            "intake": {"x": 40, "y": 140},
            "scan": {"x": 250, "y": 140},
            "vault": {"x": 470, "y": 40},
            "local_filter": {"x": 470, "y": 230},
            "ai_guide": {"x": 700, "y": 230},
            "shift": {"x": 930, "y": 140},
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


def _unique_dest(dest: Path) -> Path:
    if not dest.exists():
        return dest
    stem = dest.stem
    suffix = dest.suffix
    parent = dest.parent
    idx = 1
    while True:
        cand = parent / ("%s_%d%s" % (stem, idx, suffix))
        if not cand.exists():
            return cand
        idx += 1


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
    q_path.write_text(json.dumps({"items": items}, indent=2) + "\n", encoding="utf-8")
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
            for extra in candidates[1:]:
                trash_sources.add(extra)
                fobj = public_paths[extra]
                actions.append({
                    "id": "act_trash_" + str(fobj["id"]),
                    "file_id": fobj["id"],
                    "action": "trash",
                    "source": extra,
                    "dest": "~/.Trash/" + Path(extra).name,
                    "nsfw": False,
                    "reason": "exact duplicate of %s" % candidates[0],
                    "status": "pending",
                })

    for f in public_files:
        assert_non_nsfw(f)
        src = str(f["path"])
        if src in trash_sources or _matches_any(src, never_globs):
            continue
        cat = str(f.get("category") or "unknown")
        topic = str(f.get("topic") or "Unsorted").replace(" ", "_")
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
    (Path(aifm_dir) / "plan.json").write_text(json.dumps(plan, indent=2) + "\n", encoding="utf-8")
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
            base_trash = Path(trash_dir) if trash_dir else (Path.home() / ".Trash")
            base_trash.mkdir(parents=True, exist_ok=True)
            dest_abs = _unique_dest(base_trash / src_abs.name)
            dest_rel = str(dest_abs)
        else:
            dest_abs = _unique_dest(resolved_root / str(act["dest"]))
            dest_abs.parent.mkdir(parents=True, exist_ok=True)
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
    for mv in reversed(last_batch.get("moves") or []):
        dest_abs = Path(mv["dest_abs"]) if mv.get("dest_abs") else (resolved_root / mv["dest"])
        if not dest_abs.exists():
            continue
        orig_abs = _unique_dest(resolved_root / str(mv["source"]))
        orig_abs.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(dest_abs), str(orig_abs))
        restored.append({"from": str(dest_abs), "to": orig_abs.relative_to(resolved_root).as_posix()})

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

    orig_rel = str(target.get("original_path") or Path(str(target["path"])).name)
    cur_abs = resolved_root / str(target["path"])
    dest_rel = orig_rel
    if cur_abs.exists():
        dest_abs = _unique_dest(resolved_root / orig_rel)
        dest_abs.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(cur_abs), str(dest_abs))
        dest_rel = dest_abs.relative_to(resolved_root).as_posix()

    vault_file.write_text(json.dumps({"items": remaining}, indent=2) + "\n", encoding="utf-8")
    try:
        os.chmod(str(vault_file), 0o600)
    except OSError:
        pass

    policy = load_policy(aifm_dir)
    allow = set(str(x) for x in (policy.get("allow_non_nsfw") or []))
    allow.add(dest_rel)
    if target.get("sha256"):
        allow.add(str(target["sha256"]))
    policy["allow_non_nsfw"] = sorted(allow)
    save_policy(aifm_dir, policy)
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
    data = json.loads(q_path.read_text(encoding="utf-8"))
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

    q_path.write_text(json.dumps({"items": items}, indent=2) + "\n", encoding="utf-8")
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
