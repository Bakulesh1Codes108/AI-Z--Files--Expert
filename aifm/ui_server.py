"""Loopback-only HTTP server for the editable 6-stage node-flow workflow canvas."""

import base64
import hmac
import json
import re
import secrets
import shlex
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, Tuple

from aifm.blueprint import generate_blueprint
from aifm.context_pack import build_context_pack, estimate_tokens
from aifm.feedback import load_learned_rules, record_correction
from aifm.graph import build_graph, write_graph_and_memory
from aifm.metadata import enrich_files
from aifm.nsfw_guard import apply_nsfw_guard, sanitize_for_ui
from aifm.organizer import (
    build_autocomplete_hints,
    execute_organizer_operations,
    generate_file_suggestions,
    interpret_organizer_command,
    safe_rel_path,
)
from aifm.permissions import (
    _unique_dest,
    apply_plan,
    build_plan,
    load_policy,
    manage_lookup,
    manage_user_note,
    run_ai_cli,
    save_policy,
    undo_last_apply,
)
from aifm.scanner import scan_directory

VALID_THEMES = frozenset({
    "scifi", "robotic", "natural", "oceanic",
    "beachy", "meditative", "creative", "river",
    "blockchain", "cryptograph",
    "gmail_light", "gmail_dark", "gmail_soft",
    "custom",
})
_HEX_COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
_VALID_PATTERNS = frozenset({"dots", "hex", "grid", "waves", "clean"})
_VALID_GLASS = frozenset({"liquid", "neu", "flat"})
_VALID_ARROWS = frozenset({"liquid", "pulse", "solid"})
_VALID_LAYOUTS = frozenset({"horizontal", "vertical"})

STAGE_ORDER = ("intake", "scan", "vault", "local_filter", "ai_guide", "shift")


class CanvasController:
    """Thread-safe pipeline controller holding scan state and Pause/Stop flags."""

    def __init__(self, target_dir: Path) -> None:
        self.root = Path(target_dir).resolve()
        self.aifm_dir = self.root / ".aifm"
        self.op_lock = threading.Lock()
        self.state_lock = threading.Lock()
        self.stop_event = threading.Event()
        self.pause_event = threading.Event()
        self.pipeline_state = "idle"
        self.current_stage = "intake"
        self.last_scan: Dict[str, Any] = {}
        self.public_files = []
        self.vault_count = 0
        self.last_graph: Dict[str, Any] = {}
        self.ai_last_run: Dict[str, Any] = {}
        self.context_stats: Dict[str, Any] = {"raw_tokens": 0, "compact_tokens": 0, "savings_pct": 0.0}
        self._hydrate_from_disk()

    def _hydrate_from_disk(self) -> None:
        pub_file = self.aifm_dir / "public_inventory.json"
        if pub_file.is_file():
            try:
                loaded = json.loads(pub_file.read_text(encoding="utf-8"))
                if isinstance(loaded, dict) and isinstance(loaded.get("files"), list):
                    self.public_files = loaded["files"]
            except Exception:
                pass
        vf = self.aifm_dir / "vault-nsfw" / "vault.json"
        if vf.is_file():
            try:
                vdata = json.loads(vf.read_text(encoding="utf-8"))
                self.vault_count = len(vdata.get("items") or [])
            except Exception:
                pass
        ctx_md = self.aifm_dir / "AI_CONTEXT.md"
        if ctx_md.is_file() and self.public_files:
            try:
                raw_tok = estimate_tokens(json.dumps(self.public_files))
                compact_tok = estimate_tokens(ctx_md.read_text(encoding="utf-8"))
                savings = round((1.0 - (compact_tok / max(raw_tok, 1))) * 100.0, 1) if raw_tok else 0.0
                self.context_stats = {
                    "raw_tokens": raw_tok,
                    "compact_tokens": compact_tok,
                    "savings_pct": max(0.0, savings),
                }
            except Exception:
                pass

    def _load_notes(self) -> Dict[str, Any]:
        notes_file = self.aifm_dir / "user_notes.json"
        if notes_file.is_file():
            try:
                data = json.loads(notes_file.read_text(encoding="utf-8"))
                return data if isinstance(data, dict) else {}
            except Exception:
                pass
        return {}

    def run_scan(self, use_vlm: bool = True, dedupe: bool = False) -> Dict[str, Any]:
        with self.op_lock:
            with self.state_lock:
                self.stop_event.clear()
                self.pause_event.clear()
                self.pipeline_state = "running"
                self.current_stage = "scan"
                policy = load_policy(self.aifm_dir)

            scan = scan_directory(self.root)
            if self.stop_event.is_set() or self.pause_event.is_set():
                return self.get_state()

            with self.state_lock:
                self.current_stage = "local_filter"
            learned = load_learned_rules(self.aifm_dir)
            enriched = enrich_files(
                scan["files"],
                self.root,
                policy=policy,
                user_notes=self._load_notes(),
                learned_rules=learned,
                use_vlm=bool(use_vlm and policy.get("vlm_enabled", True)),
            )
            if self.stop_event.is_set() or self.pause_event.is_set():
                return self.get_state()

            with self.state_lock:
                self.current_stage = "vault"
            public, vaulted = apply_nsfw_guard(enriched, self.aifm_dir, policy=policy, root=self.root)
            graph = build_graph(
                public,
                scan.get("duplicates") or [],
                scan.get("hard_links") or [],
                self.root,
            )
            write_graph_and_memory(scan, public, len(vaulted), self.root)
            build_plan(public, vaulted, scan.get("duplicates") or [], policy, self.aifm_dir, dedupe=dedupe)
            ctx_stats = build_context_pack(public, graph, learned, len(vaulted), self.aifm_dir)
            (self.aifm_dir / "public_inventory.json").write_text(
                json.dumps({"files": public}, indent=2) + "\n",
                encoding="utf-8",
            )

            with self.state_lock:
                self.public_files = public
                self.vault_count = len(vaulted)
                self.last_scan = scan
                self.last_graph = graph
                self.context_stats = {
                    "raw_tokens": ctx_stats["raw_tokens"],
                    "compact_tokens": ctx_stats["compact_tokens"],
                    "savings_pct": ctx_stats["savings_pct"],
                }
                self.current_stage = "ai_guide" if not policy.get("skip_stage4") else "shift"
                self.pipeline_state = "paused" if self.current_stage == "ai_guide" else "ready"
                return self.get_state_unlocked()

    def run_ai_stage(self) -> Dict[str, Any]:
        with self.op_lock:
            with self.state_lock:
                policy = load_policy(self.aifm_dir)
                if policy.get("skip_stage4"):
                    self.current_stage = "shift"
                    self.pipeline_state = "ready"
                    return self.get_state_unlocked()
                raw_cmd = policy.get("ai_cli_cmd") or []
                cmd = shlex.split(raw_cmd) if isinstance(raw_cmd, str) else [str(x) for x in raw_cmd]
                self.stop_event.clear()
                self.pause_event.clear()
                self.pipeline_state = "running"
                self.current_stage = "ai_guide"

            res = run_ai_cli(cmd, cwd=self.root, stop_event=self.stop_event)
            with self.state_lock:
                self.ai_last_run = {
                    "cancelled": bool(res.get("cancelled")),
                    "returncode": res.get("returncode"),
                    "stderr": res.get("stderr", "")[:400],
                }
                if res.get("cancelled") or self.stop_event.is_set():
                    self.pipeline_state = "stopped"
                else:
                    self.current_stage = "shift"
                    self.pipeline_state = "ready"
                return self.get_state_unlocked()

    def step(self) -> Dict[str, Any]:
        with self.state_lock:
            has_scan = bool(self.last_scan)
            cur = self.current_stage
        if not has_scan:
            return self.run_scan(use_vlm=True)
        if cur == "ai_guide":
            return self.run_ai_stage()
        with self.state_lock:
            idx = STAGE_ORDER.index(self.current_stage) if self.current_stage in STAGE_ORDER else 0
            nxt = STAGE_ORDER[min(idx + 1, len(STAGE_ORDER) - 1)]
            self.current_stage = nxt
            self.pipeline_state = "ready" if nxt == "shift" else "paused"
            return self.get_state_unlocked()

    def pause(self) -> Dict[str, Any]:
        with self.state_lock:
            self.pause_event.set()
            self.pipeline_state = "paused"
            return self.get_state_unlocked()

    def stop(self) -> Dict[str, Any]:
        with self.state_lock:
            self.stop_event.set()
            self.pipeline_state = "stopped"
            return self.get_state_unlocked()

    def get_state(self) -> Dict[str, Any]:
        with self.state_lock:
            return self.get_state_unlocked()

    def get_state_unlocked(self) -> Dict[str, Any]:
        policy = load_policy(self.aifm_dir)
        plan_actions = []
        plan_file = self.aifm_dir / "plan.json"
        if plan_file.is_file():
            try:
                plan_actions = json.loads(plan_file.read_text(encoding="utf-8")).get("actions") or []
            except Exception:
                pass

        lookup_items = manage_lookup(self.aifm_dir, "list")
        raw_payload = {
            "workspace_root": str(self.root),
            "pipeline_state": self.pipeline_state,
            "current_stage": self.current_stage,
            "policy": policy,
            "files": self.public_files,
            "plan": plan_actions,
            "lookup_queue": lookup_items,
            "vault_locked_count": self.vault_count,
            "ai_last_run": self.ai_last_run,
            "learned_rules": load_learned_rules(self.aifm_dir),
            "context_stats": getattr(self, "context_stats", {"raw_tokens": 0, "compact_tokens": 0, "savings_pct": 0.0}),
            "suggestions": generate_file_suggestions(self.public_files, self.root),
            "autocomplete_hints": build_autocomplete_hints(self.public_files),
        }
        return sanitize_for_ui(raw_payload)

    def switch_workspace(self, folder_path: str) -> Dict[str, Any]:
        target = Path(str(folder_path or "").strip()).expanduser().resolve()
        if not target.is_dir():
            raise ValueError("Folder does not exist: %s" % target)
        home = Path.home().resolve()
        blocked = {Path("/").resolve(), home / ".ssh", home / ".aws", home / ".gnupg"}
        if target in blocked or target.name == ".aifm":
            raise PermissionError("Refusing protected system or credential directory: %s" % target)
        with self.op_lock:
            with self.state_lock:
                self.root = target
                self.aifm_dir = target / ".aifm"
                self.public_files = []
                self.vault_count = 0
                self.last_graph = {}
                self.last_scan = {}
                self.context_stats = {"raw_tokens": 0, "compact_tokens": 0, "savings_pct": 0.0}
                self._hydrate_from_disk()
        return self.run_scan(use_vlm=False)


def create_ui_server(target_dir: Path, port: int = 0) -> Tuple[ThreadingHTTPServer, str]:
    """Create loopback-only ThreadingHTTPServer with session token auth and strict CSP."""
    controller = CanvasController(target_dir)
    token = secrets.token_hex(24)
    cookie_name = "aifm-session-key"
    ui_html = (Path(__file__).resolve().parent / "ui" / "index.html").read_bytes()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:
            return

        def _is_authorized(self) -> bool:
            parsed = urllib.parse.urlparse(self.path)
            qs = urllib.parse.parse_qs(parsed.query)
            key = (qs.get("key") or [None])[0]
            if key and hmac.compare_digest(str(key), token):
                return True
            cookie_hdr = self.headers.get("Cookie") or ""
            for part in cookie_hdr.split(";"):
                if "=" not in part:
                    continue
                k, v = part.split("=", 1)
                if k.strip() == cookie_name and hmac.compare_digest(v.strip(), token):
                    return True
            return False

        def _send_headers(self, status: int, content_type: str, set_cookie: bool = False) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header(
                "Content-Security-Policy",
                "default-src 'self' 'unsafe-inline'; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'",
            )
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("Cache-Control", "no-store")
            if set_cookie:
                self.send_header("Set-Cookie", "%s=%s; HttpOnly; SameSite=Strict; Path=/" % (cookie_name, token))
            self.end_headers()

        def _send_json(self, status: int, data: Dict[str, Any]) -> None:
            safe = sanitize_for_ui(data)
            self._send_headers(status, "application/json; charset=utf-8")
            self.wfile.write(json.dumps(safe).encode("utf-8"))

        def _read_json(self) -> Dict[str, Any]:
            length = int(self.headers.get("Content-Length") or 0)
            if length <= 0:
                return {}
            raw = self.rfile.read(min(length, 32 * 1024 * 1024))
            parsed = json.loads(raw.decode("utf-8"))
            return parsed if isinstance(parsed, dict) else {}

        def do_GET(self) -> None:
            if not self._is_authorized():
                self._send_headers(403, "text/plain; charset=utf-8")
                self.wfile.write(b"Forbidden: session key required")
                return
            path = urllib.parse.urlparse(self.path).path
            if path == "/":
                self._send_headers(200, "text/html; charset=utf-8", set_cookie=True)
                self.wfile.write(ui_html)
            elif path == "/api/state":
                self._send_json(200, controller.get_state())
            else:
                self._send_json(404, {"error": "Not found"})

        def do_POST(self) -> None:
            if not self._is_authorized():
                self._send_headers(403, "text/plain; charset=utf-8")
                self.wfile.write(b"Forbidden: session key required")
                return
            path = urllib.parse.urlparse(self.path).path
            try:
                body = self._read_json()
                if path == "/api/scan":
                    self._send_json(200, controller.run_scan(use_vlm=body.get("use_vlm", True), dedupe=bool(body.get("dedupe", False))))
                elif path == "/api/run-ai":
                    self._send_json(200, controller.run_ai_stage())
                elif path == "/api/step":
                    self._send_json(200, controller.step())
                elif path == "/api/pause":
                    self._send_json(200, controller.pause())
                elif path == "/api/stop":
                    self._send_json(200, controller.stop())
                elif path == "/api/node-config":
                    policy = load_policy(controller.aifm_dir)
                    for k in ("vlm_enabled", "skip_stage4", "never_touch_globs", "always_vault_globs", "topic_rules", "node_positions", "ai_cli_cmd"):
                        if k in body:
                            policy[k] = body[k]
                    if "ui_theme" in body:
                        theme_val = str(body["ui_theme"]).strip().lower()
                        if theme_val not in VALID_THEMES:
                            raise ValueError("Unsupported theme: %s" % theme_val)
                        policy["ui_theme"] = theme_val
                    if "canvas_layout" in body:
                        layout_val = str(body["canvas_layout"]).strip().lower()
                        if layout_val not in _VALID_LAYOUTS:
                            raise ValueError("Unsupported canvas_layout: %s" % layout_val)
                        policy["canvas_layout"] = layout_val
                    if "custom_theme" in body and isinstance(body["custom_theme"], dict):
                        cur_custom = dict(policy.get("custom_theme") or {})
                        incoming = body["custom_theme"]
                        for ck in ("bg", "panel", "card", "accent"):
                            if ck in incoming:
                                val = str(incoming[ck]).strip()
                                if not _HEX_COLOR_RE.match(val):
                                    raise ValueError("Invalid hex color for %s: %s" % (ck, val))
                                cur_custom[ck] = val
                        if "pattern" in incoming and str(incoming["pattern"]) in _VALID_PATTERNS:
                            cur_custom["pattern"] = str(incoming["pattern"])
                        if "glass" in incoming and str(incoming["glass"]) in _VALID_GLASS:
                            cur_custom["glass"] = str(incoming["glass"])
                        if "arrow_style" in incoming and str(incoming["arrow_style"]) in _VALID_ARROWS:
                            cur_custom["arrow_style"] = str(incoming["arrow_style"])
                        policy["custom_theme"] = cur_custom
                    save_policy(controller.aifm_dir, policy)
                    self._send_json(200, controller.get_state())
                elif path == "/api/drop":
                    dropped = body.get("files") or []
                    if not isinstance(dropped, list) or not dropped:
                        raise ValueError("Expected non-empty files list")
                    inbox = controller.root / "Inbox_Drop"
                    inbox.mkdir(parents=True, exist_ok=True)
                    resolved_inbox = inbox.resolve()
                    for entry in dropped[:200]:
                        rel_candidate = str(entry.get("rel_path") or entry.get("name") or "")
                        clean_rel = safe_rel_path(rel_candidate)
                        raw_bytes = base64.b64decode(str(entry.get("content_b64") or ""), validate=True)
                        if len(raw_bytes) > 20 * 1024 * 1024:
                            raise ValueError("Dropped file exceeds 20 MB limit")
                        dest_abs = _unique_dest((resolved_inbox / clean_rel).resolve())
                        if resolved_inbox not in dest_abs.parents:
                            raise ValueError("Unsafe dropped path outside Inbox_Drop")
                        dest_abs.parent.mkdir(parents=True, exist_ok=True)
                        dest_abs.write_bytes(raw_bytes)
                    self._send_json(200, controller.run_scan(use_vlm=bool(body.get("use_vlm", True))))
                elif path == "/api/workspace":
                    self._send_json(200, controller.switch_workspace(str(body.get("path") or "")))
                elif path == "/api/chat":
                    msg = str(body.get("message") or "")
                    res = interpret_organizer_command(msg, controller.public_files, controller.root)
                    self._send_json(200, res)
                elif path == "/api/organize":
                    ops = body.get("operations") or []
                    res = execute_organizer_operations(
                        controller.root,
                        controller.aifm_dir,
                        ops,
                        approved=bool(body.get("approved", False)),
                    )
                    state = controller.run_scan(use_vlm=False)
                    state["organize_result"] = res
                    self._send_json(200, state)
                elif path == "/api/learn":
                    fid = str(body.get("file_id") or "")
                    right_label = str(body.get("right_label") or "").strip()
                    if not fid or not right_label:
                        raise ValueError("file_id and right_label are required")
                    cur_files = controller.get_state().get("files") or []
                    item = next((f for f in cur_files if f.get("id") == fid), {"id": fid, "path": fid, "tags": []})
                    wrong_label = str(body.get("wrong_label") or item.get("topic") or "")
                    record_correction(
                        controller.aifm_dir,
                        item,
                        wrong_label=wrong_label,
                        right_label=right_label,
                        correction_type=str(body.get("correction_type") or "topic"),
                        note=str(body.get("note") or ""),
                    )
                    self._send_json(200, controller.run_scan(use_vlm=False))
                elif path == "/api/apply":
                    apply_plan(
                        controller.root,
                        controller.aifm_dir,
                        approve_ids=body.get("approve_ids") or [],
                        approve_all=bool(body.get("approve_all", False)),
                    )
                    self._send_json(200, controller.get_state())
                elif path == "/api/undo":
                    undo_last_apply(controller.root, controller.aifm_dir)
                    self._send_json(200, controller.get_state())
                elif path == "/api/lookup":
                    manage_lookup(
                        controller.aifm_dir,
                        str(body.get("action") or "list"),
                        file_id=body.get("file_id"),
                        summary=str(body.get("summary") or ""),
                    )
                    self._send_json(200, controller.get_state())
                elif path == "/api/note":
                    manage_user_note(
                        controller.aifm_dir,
                        str(body.get("action") or "add"),
                        str(body.get("file_id") or ""),
                        description=body.get("description"),
                        topic=body.get("topic"),
                        tags=body.get("tags"),
                        confirmed=bool(body.get("confirmed", False)),
                    )
                    controller.run_scan(use_vlm=False)
                    self._send_json(200, controller.get_state())
                elif path == "/api/goal":
                    generate_blueprint(
                        str(body.get("goal") or "documentary"),
                        controller.public_files,
                        controller.last_graph,
                        controller.aifm_dir,
                    )
                    self._send_json(200, controller.get_state())
                else:
                    self._send_json(404, {"error": "Not found"})
            except PermissionError as exc:
                self._send_json(403, {"error": str(exc)})
            except Exception as exc:
                self._send_json(400, {"error": str(exc)})

    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    return server, token
