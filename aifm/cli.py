"""Unified CLI for AI-Z Files Expert (aifm)."""

import argparse
import json
import os
import shutil
import subprocess
import sys
import webbrowser
from pathlib import Path
from typing import Any, Dict, List, Optional

from aifm import SCHEMA_VERSION, __version__
from aifm.algo_classifier import ALGO_CLASSIFIER_VERSION
from aifm.activity_log import format_logs_for_ai
from aifm.blueprint import generate_blueprint
from aifm.context_pack import build_context_pack
from aifm.feedback import load_learned_rules, record_correction
from aifm.graph import build_graph, write_graph_and_memory
from aifm.metadata import enrich_files
from aifm.nsfw_guard import apply_nsfw_guard
from aifm.organizer import execute_organizer_operations, interpret_organizer_command
from aifm.permissions import (
    apply_plan,
    build_plan,
    load_policy,
    manage_lookup,
    manage_user_note,
    undo_last_apply,
    vault_restore,
)
from aifm.scanner import scan_directory
from aifm.ui_server import create_ui_server


def _load_notes(aifm_dir: Path) -> Dict[str, Any]:
    nf = aifm_dir / "user_notes.json"
    if nf.is_file():
        try:
            data = json.loads(nf.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except Exception:
            pass
    return {}


def _run_full_scan(target: Path, use_vlm: bool = True, dedupe: bool = False) -> Dict[str, Any]:
    root = target.resolve()
    aifm_dir = root / ".aifm"
    policy = load_policy(aifm_dir)
    learned = load_learned_rules(aifm_dir)
    scan = scan_directory(root)
    enriched = enrich_files(
        scan["files"],
        root,
        policy=policy,
        user_notes=_load_notes(aifm_dir),
        learned_rules=learned,
        use_vlm=bool(use_vlm and policy.get("vlm_enabled", True)),
    )
    public, vaulted = apply_nsfw_guard(enriched, aifm_dir, policy=policy, root=root)
    graph = build_graph(public, scan.get("duplicates") or [], scan.get("hard_links") or [], root)
    write_graph_and_memory(scan, public, len(vaulted), root)
    plan = build_plan(public, vaulted, scan.get("duplicates") or [], policy, aifm_dir, dedupe=dedupe)
    ctx_stats = build_context_pack(public, graph, learned, len(vaulted), aifm_dir)
    (aifm_dir / "public_inventory.json").write_text(
        json.dumps({"files": public}, indent=2) + "\n",
        encoding="utf-8",
    )
    return {
        "scan": scan,
        "public": public,
        "vaulted_count": len(vaulted),
        "graph": graph,
        "plan": plan,
        "context": ctx_stats,
    }


def _cmd_scan(args: argparse.Namespace) -> int:
    res = _run_full_scan(Path(args.target), use_vlm=not args.no_vlm, dedupe=args.dedupe)
    sec_warn = sum(1 for f in res["public"] if f.get("threat_level") in ("medium", "high"))
    print(
        "Scan complete (aifm %s) — Public files: %d | Vaulted (locked): %d | Security warnings: %d | Pending actions: %d | AI Context: %d tok (%.1f%% saved)"
        % (
            __version__,
            len(res["public"]),
            res["vaulted_count"],
            sec_warn,
            len(res["plan"]["actions"]),
            res["context"]["compact_tokens"],
            res["context"]["savings_pct"],
        )
    )
    return 0


def _cmd_status(args: argparse.Namespace) -> int:
    root = Path(args.target).resolve()
    aifm_dir = root / ".aifm"
    pub_file = aifm_dir / "public_inventory.json"
    vault_file = aifm_dir / "vault-nsfw" / "vault.json"
    plan_file = aifm_dir / "plan.json"

    pub_files = json.loads(pub_file.read_text(encoding="utf-8")).get("files", []) if pub_file.is_file() else []
    vault_items = json.loads(vault_file.read_text(encoding="utf-8")).get("items", []) if vault_file.is_file() else []
    actions = json.loads(plan_file.read_text(encoding="utf-8")).get("actions", []) if plan_file.is_file() else []

    print("Root: %s" % root)
    print("Public files: %d" % len(pub_files))
    print("Vaulted (locked): %d" % len(vault_items))
    print("Pending plan actions: %d" % sum(1 for a in actions if a.get("status") == "pending"))
    if args.show_vault and vault_items:
        print("Vault items (local only):")
        for v in vault_items:
            print("  - %s (%s)" % (v["id"], v["path"]))
    return 0


def _cmd_plan(args: argparse.Namespace) -> int:
    root = Path(args.target).resolve()
    aifm_dir = root / ".aifm"
    if args.dedupe or not (aifm_dir / "plan.json").is_file():
        _run_full_scan(root, use_vlm=False, dedupe=args.dedupe)
    plan = json.loads((aifm_dir / "plan.json").read_text(encoding="utf-8"))
    for act in plan.get("actions") or []:
        if act.get("nsfw"):
            print("[%s] %s: <NSFW-LOCKED> -> .aifm/vault-nsfw/<locked> (%s)" % (act["status"], act["id"], act["reason"]))
        else:
            print("[%s] %s: %s -> %s (%s)" % (act["status"], act["id"], act["source"], act["dest"], act["reason"]))
    return 0


def _cmd_apply(args: argparse.Namespace) -> int:
    root = Path(args.target).resolve()
    aifm_dir = root / ".aifm"
    approve_ids = [x.strip() for x in (args.approve or "").split(",") if x.strip()]
    moved = apply_plan(root, aifm_dir, approve_ids=approve_ids, approve_all=args.approve_all)
    print("Applied %d approved actions." % len(moved))
    return 0


def _cmd_undo(args: argparse.Namespace) -> int:
    root = Path(args.target).resolve()
    restored = undo_last_apply(root, root / ".aifm")
    print("Restored %d files from last apply batch." % len(restored))
    return 0


def _cmd_vault(args: argparse.Namespace) -> int:
    root = Path(args.target).resolve()
    aifm_dir = root / ".aifm"
    if args.vault_action == "list":
        vf = aifm_dir / "vault-nsfw" / "vault.json"
        items = json.loads(vf.read_text(encoding="utf-8")).get("items", []) if vf.is_file() else []
        for v in items:
            print("%s\t%s\t%s" % (v["id"], v.get("in_vault", False), v["path"]))
        return 0
    if args.vault_action == "restore":
        if not args.file_id:
            print("file_id required for vault restore", file=sys.stderr)
            return 2
        dest = vault_restore(root, aifm_dir, args.file_id)
        print("Restored %s and allowlisted in policy.json" % dest)
        return 0
    return 2


def _cmd_lookup(args: argparse.Namespace) -> int:
    aifm_dir = Path(args.target).resolve() / ".aifm"
    rows = manage_lookup(aifm_dir, args.lookup_action, file_id=args.file_id, summary=args.summary or "")
    if args.lookup_action == "list":
        for r in rows:
            print("%s\t[%s]\t%s\t%s" % (r["id"], r["status"], r["path"], r.get("summary", "")))
    else:
        print("Lookup updated (%d non-NSFW items)." % len(rows))
    return 0


def _cmd_note(args: argparse.Namespace) -> int:
    aifm_dir = Path(args.target).resolve() / ".aifm"
    tags = [t.strip() for t in (args.tags or "").split(",") if t.strip()] if args.tags is not None else None
    manage_user_note(
        aifm_dir,
        args.note_action,
        args.file_id,
        description=args.desc,
        topic=args.topic,
        tags=tags,
        confirmed=args.confirm,
    )
    print("Updated user note for %s" % args.file_id)
    return 0


def _cmd_goal(args: argparse.Namespace) -> int:
    root = Path(args.target).resolve()
    aifm_dir = root / ".aifm"
    pub_file = aifm_dir / "public_inventory.json"
    graph_file = aifm_dir / "graph.json"
    if not pub_file.is_file():
        res = _run_full_scan(root, use_vlm=False)
        public = res["public"]
        graph = res["graph"]
    else:
        public = json.loads(pub_file.read_text(encoding="utf-8")).get("files", [])
        graph = json.loads(graph_file.read_text(encoding="utf-8")) if graph_file.is_file() else {}
    bp_json, bp_md = generate_blueprint(args.goal_name, public, graph, aifm_dir)
    print("Generated blueprint: %s and %s" % (bp_md, bp_json))
    return 0


def _cmd_context(args: argparse.Namespace) -> int:
    root = Path(args.target).resolve()
    aifm_dir = root / ".aifm"
    pub_file = aifm_dir / "public_inventory.json"
    graph_file = aifm_dir / "graph.json"
    if not pub_file.is_file():
        res = _run_full_scan(root, use_vlm=False)
        public, graph, vault_cnt = res["public"], res["graph"], res["vaulted_count"]
    else:
        public = json.loads(pub_file.read_text(encoding="utf-8")).get("files", [])
        graph = json.loads(graph_file.read_text(encoding="utf-8")) if graph_file.is_file() else {}
        vf = aifm_dir / "vault-nsfw" / "vault.json"
        vault_cnt = len(json.loads(vf.read_text(encoding="utf-8")).get("items", [])) if vf.is_file() else 0
    ctx = build_context_pack(
        public,
        graph,
        load_learned_rules(aifm_dir),
        vault_cnt,
        aifm_dir,
        token_budget=args.budget,
        query=args.query or "",
    )
    print(ctx["markdown"])
    print("--- Token savings: %d -> %d tokens (%.1f%% saved) ---" % (ctx["raw_tokens"], ctx["compact_tokens"], ctx["savings_pct"]))
    return 0


def _cmd_learn(args: argparse.Namespace) -> int:
    root = Path(args.target).resolve()
    aifm_dir = root / ".aifm"
    if args.learn_action == "list":
        for r in load_learned_rules(aifm_dir):
            print("%s\t[%s x%d]\t%s -> %s (%s)" % (r["id"], r["correction_type"], r.get("hits", 1), r.get("wrong_label"), r.get("right_label"), ",".join(r.get("tokens") or [])))
        return 0
    if args.learn_action == "correct":
        if not args.file_id or not args.topic:
            raise ValueError("file_id and --topic required for learn correct")
        pub_file = aifm_dir / "public_inventory.json"
        pub = json.loads(pub_file.read_text(encoding="utf-8")).get("files", []) if pub_file.is_file() else []
        item = next((f for f in pub if f.get("id") == args.file_id), {"id": args.file_id, "path": args.file_id, "tags": []})
        rule = record_correction(aifm_dir, item, args.wrong or item.get("topic", ""), args.topic, "topic", note=args.note or "")
        print("Learned correction %s: %s -> %s" % (rule["id"], rule["wrong_label"], rule["right_label"]))
        return 0
    return 2


def _cmd_chat(args: argparse.Namespace) -> int:
    root = Path(args.target).resolve()
    aifm_dir = root / ".aifm"
    pub_file = aifm_dir / "public_inventory.json"
    if not pub_file.is_file():
        pub = _run_full_scan(root, use_vlm=False)["public"]
    else:
        pub = json.loads(pub_file.read_text(encoding="utf-8")).get("files", [])
    res = interpret_organizer_command(args.instruction, pub, root)
    print(res["formatted_command"])
    for op in res["proposed_operations"]:
        print("  - [%s] %s -> %s" % (op.get("op"), op.get("source", "-"), op.get("dest", "")))
    if args.confirm:
        out = execute_organizer_operations(root, aifm_dir, res["proposed_operations"], approved=True)
        print("Applied (dirs: %d, files created: %d, moved: %d)" % (len(out["created_dirs"]), len(out["created_files"]), len(out["moved"])))
    else:
        print("Dry-run only. Re-run with --confirm to execute.")
    return 0


def _cmd_logs(args: argparse.Namespace) -> int:
    root = Path(args.target).resolve()
    print(format_logs_for_ai(root / ".aifm", limit=args.limit))
    return 0


def _open_native_app_window(url: str) -> bool:
    """Launch UI in a frameless chromeless desktop window (--app=...) when Chromium/Edge is installed."""
    candidates = [
        "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
        "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
        "/Applications/Brave Browser.app/Contents/MacOS/Brave Browser",
        shutil.which("google-chrome"),
        shutil.which("chromium"),
        shutil.which("microsoft-edge"),
        shutil.which("msedge"),
        shutil.which("chrome"),
    ]
    if os.name == "nt":
        for prog in (os.environ.get("ProgramFiles", ""), os.environ.get("ProgramFiles(x86)", "")):
            if prog:
                candidates.extend([
                    os.path.join(prog, "Microsoft", "Edge", "Application", "msedge.exe"),
                    os.path.join(prog, "Google", "Chrome", "Application", "chrome.exe"),
                ])
    for exe in candidates:
        if exe and Path(exe).is_file():
            try:
                subprocess.Popen(
                    [str(exe), "--app=" + url, "--new-window", "--window-size=1440,900"],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
                return True
            except OSError:
                continue
    return False


def _cmd_ui(args: argparse.Namespace) -> int:
    root = Path(args.target).resolve()
    req_key = bool(getattr(args, "require_key", False))
    server, token = create_ui_server(root, port=args.port, require_key=req_key)
    host, port = server.server_address
    url = ("http://%s:%d/?key=%s" % (host, port, token)) if req_key else ("http://%s:%d/" % (host, port))
    print("AI-Z Files Expert UI listening at %s" % url)
    if not args.no_open:
        if not (getattr(args, "app", False) and _open_native_app_window(url)):
            webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.shutdown()
        server.server_close()
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="aifm", description="AI-Z Files Expert CLI")
    parser.add_argument(
        "--version",
        action="version",
        version="aifm %s (schema v%s, algo-cv %s)" % (__version__, SCHEMA_VERSION, ALGO_CLASSIFIER_VERSION),
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_scan = sub.add_parser("scan", help="Scan folder and build memory, graph, and dry-run plan")
    p_scan.add_argument("target", nargs="?", default=".")
    p_scan.add_argument("--no-vlm", action="store_true")
    p_scan.add_argument("--dedupe", action="store_true")
    p_scan.set_defaults(func=_cmd_scan)

    p_stat = sub.add_parser("status", help="Show local summary")
    p_stat.add_argument("target", nargs="?", default=".")
    p_stat.add_argument("--show-vault", action="store_true")
    p_stat.set_defaults(func=_cmd_status)

    p_plan = sub.add_parser("plan", help="Show dry-run organization plan")
    p_plan.add_argument("target", nargs="?", default=".")
    p_plan.add_argument("--dedupe", action="store_true")
    p_plan.set_defaults(func=_cmd_plan)

    p_apply = sub.add_parser("apply", help="Apply user-approved plan actions")
    p_apply.add_argument("target", nargs="?", default=".")
    p_apply.add_argument("--approve", default="", help="Comma-separated action IDs")
    p_apply.add_argument("--approve-all", action="store_true")
    p_apply.set_defaults(func=_cmd_apply)

    p_undo = sub.add_parser("undo", help="Undo last apply batch")
    p_undo.add_argument("target", nargs="?", default=".")
    p_undo.set_defaults(func=_cmd_undo)

    p_vault = sub.add_parser("vault", help="Manage isolated NSFW vault")
    p_vault.add_argument("target", nargs="?", default=".")
    p_vault.add_argument("vault_action", choices=["list", "restore"])
    p_vault.add_argument("file_id", nargs="?")
    p_vault.set_defaults(func=_cmd_vault)

    p_lookup = sub.add_parser("lookup", help="Manage non-NSFW lookup approval queue")
    p_lookup.add_argument("target", nargs="?", default=".")
    p_lookup.add_argument("lookup_action", choices=["list", "approve", "deny", "record"])
    p_lookup.add_argument("file_id", nargs="?")
    p_lookup.add_argument("--summary", default="")
    p_lookup.set_defaults(func=_cmd_lookup)

    p_note = sub.add_parser("note", help="Add, edit, or delete user file descriptions")
    p_note.add_argument("target", nargs="?", default=".")
    p_note.add_argument("note_action", choices=["add", "edit", "delete"])
    p_note.add_argument("file_id")
    p_note.add_argument("--desc", default=None)
    p_note.add_argument("--topic", default=None)
    p_note.add_argument("--tags", default=None)
    p_note.add_argument("--confirm", action="store_true")
    p_note.set_defaults(func=_cmd_note)

    p_goal = sub.add_parser("goal", help="Generate documentary/course/report production blueprint")
    p_goal.add_argument("target", nargs="?", default=".")
    p_goal.add_argument("goal_name", nargs="?", default="documentary")
    p_goal.set_defaults(func=_cmd_goal)

    p_ctx = sub.add_parser("context", help="Generate token-minimized full-info AI context pack")
    p_ctx.add_argument("target", nargs="?", default=".")
    p_ctx.add_argument("--budget", type=int, default=1200)
    p_ctx.add_argument("--query", default="")
    p_ctx.set_defaults(func=_cmd_context)

    p_learn = sub.add_parser("learn", help="View or teach self-improving correction rules")
    p_learn.add_argument("target", nargs="?", default=".")
    p_learn.add_argument("learn_action", choices=["list", "correct"])
    p_learn.add_argument("file_id", nargs="?")
    p_learn.add_argument("--topic", default=None)
    p_learn.add_argument("--wrong", default=None)
    p_learn.add_argument("--note", default="")
    p_learn.set_defaults(func=_cmd_learn)

    p_chat = sub.add_parser("chat", help="Translate noisy organize commands and apply with --confirm")
    p_chat.add_argument("target", nargs="?", default=".")
    p_chat.add_argument("instruction")
    p_chat.add_argument("--confirm", action="store_true")
    p_chat.set_defaults(func=_cmd_chat)

    p_logs = sub.add_parser("logs", help="Show recent redacted activity & AI diagnostic logs")
    p_logs.add_argument("target", nargs="?", default=".")
    p_logs.add_argument("--limit", type=int, default=30)
    p_logs.set_defaults(func=_cmd_logs)

    p_ui = sub.add_parser("ui", help="Launch local 127.0.0.1 editable node-flow canvas UI")
    p_ui.add_argument("target", nargs="?", default=".")
    p_ui.add_argument("--port", type=int, default=0)
    p_ui.add_argument("--no-open", action="store_true")
    p_ui.add_argument("--app", action="store_true", help="Open in chromeless native desktop app window (--app)")
    p_ui.add_argument("--require-key", action="store_true", help="Require ?key= URL token even for GET /")
    p_ui.set_defaults(func=_cmd_ui)

    return parser


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except (PermissionError, ValueError, KeyError, FileNotFoundError) as exc:
        print("Error: %s" % exc, file=sys.stderr)
        return 1
