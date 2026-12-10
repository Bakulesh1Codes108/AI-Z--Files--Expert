"""Loopback-only HTTP server for the editable 6-stage node-flow workflow canvas."""

import hmac
import json
import secrets
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, Tuple

from aifm.blueprint import generate_blueprint
from aifm.graph import build_graph, write_graph_and_memory
from aifm.metadata import enrich_files
from aifm.nsfw_guard import apply_nsfw_guard, sanitize_for_ui
from aifm.permissions import (
    apply_plan,
    build_plan,
    load_policy,
    manage_lookup,
    manage_user_note,
    save_policy,
    undo_last_apply,
)
from aifm.scanner import scan_directory

STAGE_ORDER = ("intake", "scan", "vault", "local_filter", "ai_guide", "shift")


class CanvasController:
    """Thread-safe pipeline controller holding scan state and Pause/Stop flags."""

    def __init__(self, target_dir: Path) -> None:
        self.root = Path(target_dir).resolve()
        self.aifm_dir = self.root / ".aifm"
        self.lock = threading.Lock()
        self.stop_event = threading.Event()
        self.pipeline_state = "idle"
        self.current_stage = "intake"
        self.last_scan: Dict[str, Any] = {}
        self.public_files = []
        self.vault_count = 0
        self.last_graph: Dict[str, Any] = {}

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
        with self.lock:
            self.stop_event.clear()
            self.pipeline_state = "running"
            self.current_stage = "scan"
            policy = load_policy(self.aifm_dir)
            scan = scan_directory(self.root)
            if self.stop_event.is_set():
                self.pipeline_state = "stopped"
                return self.get_state_unlocked()

            self.current_stage = "local_filter"
            enriched = enrich_files(
                scan["files"],
                self.root,
                policy=policy,
                user_notes=self._load_notes(),
                use_vlm=bool(use_vlm and policy.get("vlm_enabled", True)),
            )
            self.current_stage = "vault"
            public, vaulted = apply_nsfw_guard(enriched, self.aifm_dir, policy=policy)
            self.public_files = public
            self.vault_count = len(vaulted)
            self.last_scan = scan
            self.last_graph = build_graph(
                public,
                scan.get("duplicates") or [],
                scan.get("hard_links") or [],
                self.root,
            )
            write_graph_and_memory(scan, public, len(vaulted), self.root)
            build_plan(public, vaulted, scan.get("duplicates") or [], policy, self.aifm_dir, dedupe=dedupe)
            self.current_stage = "ai_guide" if not policy.get("skip_stage4") else "shift"
            self.pipeline_state = "paused" if self.current_stage == "ai_guide" else "ready"
            return self.get_state_unlocked()

    def step(self) -> Dict[str, Any]:
        with self.lock:
            if not self.last_scan:
                pass
            else:
                idx = STAGE_ORDER.index(self.current_stage) if self.current_stage in STAGE_ORDER else 0
                nxt = STAGE_ORDER[min(idx + 1, len(STAGE_ORDER) - 1)]
                self.current_stage = nxt
                self.pipeline_state = "ready" if nxt == "shift" else "paused"
                return self.get_state_unlocked()
        return self.run_scan(use_vlm=True)

    def pause(self) -> Dict[str, Any]:
        with self.lock:
            self.pipeline_state = "paused"
            return self.get_state_unlocked()

    def stop(self) -> Dict[str, Any]:
        with self.lock:
            self.stop_event.set()
            self.pipeline_state = "stopped"
            return self.get_state_unlocked()

    def get_state(self) -> Dict[str, Any]:
        with self.lock:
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
            "pipeline_state": self.pipeline_state,
            "current_stage": self.current_stage,
            "policy": policy,
            "files": self.public_files,
            "plan": plan_actions,
            "lookup_queue": lookup_items,
            "vault_locked_count": self.vault_count,
        }
        return sanitize_for_ui(raw_payload)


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
            raw = self.rfile.read(min(length, 1024 * 1024))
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
                    self._send_json(200, controller.run_scan(use_vlm=body.get("use_vlm", True)))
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
                    save_policy(controller.aifm_dir, policy)
                    self._send_json(200, controller.get_state())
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
