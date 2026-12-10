import json
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

from aifm.ui_server import create_ui_server


def _req(url: str, method: str = "GET", body=None):
    data = json.dumps(body).encode("utf-8") if body is not None else None
    headers = {"Content-Type": "application/json"} if body is not None else {}
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    return urllib.request.urlopen(req, timeout=5)


class TestUiServer(unittest.TestCase):
    def test_requires_session_token_and_sets_strict_csp(self):
        with tempfile.TemporaryDirectory() as tmp:
            server, token = create_ui_server(Path(tmp), port=0)
            host, port = server.server_address
            t = threading.Thread(target=server.serve_forever, daemon=True)
            t.start()
            try:
                base = "http://%s:%d" % (host, port)
                # /api/* routes always require session token / HttpOnly SameSite=Strict cookie
                with self.assertRaises(urllib.error.HTTPError) as ctx:
                    _req(base + "/api/state")
                self.assertEqual(ctx.exception.code, 403)

                # Local GET / opens directly for the user and sets HttpOnly SameSite=Strict cookie + CSP
                with _req(base + "/") as resp:
                    self.assertEqual(resp.status, 200)
                    set_cookie = resp.headers.get("Set-Cookie", "")
                    self.assertIn("HttpOnly", set_cookie)
                    self.assertIn("SameSite=Strict", set_cookie)
                    csp = resp.headers.get("Content-Security-Policy", "")
                    self.assertIn("default-src 'self'", csp)
                    html = resp.read().decode("utf-8")
                    self.assertNotIn("https://", html)
                    self.assertNotIn("http://", html)
                    self.assertIn("AI-Z Files Expert", html)
            finally:
                server.shutdown()
                server.server_close()

        # Optional --require-key locks bare GET / too
        with tempfile.TemporaryDirectory() as tmp2:
            s2, tok2 = create_ui_server(Path(tmp2), port=0, require_key=True)
            h2, p2 = s2.server_address
            t2 = threading.Thread(target=s2.serve_forever, daemon=True)
            t2.start()
            try:
                b2 = "http://%s:%d" % (h2, p2)
                with self.assertRaises(urllib.error.HTTPError) as ctx2:
                    _req(b2 + "/")
                self.assertEqual(ctx2.exception.code, 403)
                with _req(b2 + "/?key=" + tok2) as resp2:
                    self.assertEqual(resp2.status, 200)
            finally:
                s2.shutdown()
                s2.server_close()

    def test_api_state_strips_nsfw_details_and_reports_locked_count(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "shrimp_tank.jpg").write_bytes(b"\xff\xd8\xff\xe0\x00\x10JFIF")
            (root / "nsfw_secret_photo.jpg").write_bytes(b"\xff\xd8\xff\xe0\x00\x10JFIF")

            server, token = create_ui_server(root, port=0)
            host, port = server.server_address
            t = threading.Thread(target=server.serve_forever, daemon=True)
            t.start()
            try:
                base = "http://%s:%d" % (host, port)
                with _req(base + "/api/scan?key=" + token, method="POST", body={"use_vlm": False}) as resp:
                    self.assertEqual(resp.status, 200)

                with _req(base + "/api/state?key=" + token) as resp:
                    raw_text = resp.read().decode("utf-8")
                    self.assertNotIn("nsfw_secret_photo.jpg", raw_text)
                    data = json.loads(raw_text)
                    self.assertEqual(data["vault_locked_count"], 1)
                    self.assertEqual(len(data["files"]), 1)
                    self.assertEqual(data["files"][0]["path"], "shrimp_tank.jpg")
            finally:
                server.shutdown()
                server.server_close()

    def test_pause_stop_node_config_and_user_note_via_api(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "notes.md").write_text("# My Plan\n", encoding="utf-8")

            server, token = create_ui_server(root, port=0)
            host, port = server.server_address
            t = threading.Thread(target=server.serve_forever, daemon=True)
            t.start()
            try:
                base = "http://%s:%d" % (host, port)
                with _req(
                    base + "/api/node-config?key=" + token,
                    method="POST",
                    body={"skip_stage4": True, "topic_rules": {"CustomTopic": ["plan"]}},
                ) as resp:
                    self.assertEqual(resp.status, 200)

                with _req(base + "/api/pause?key=" + token, method="POST", body={}) as resp:
                    self.assertEqual(json.loads(resp.read().decode("utf-8"))["pipeline_state"], "paused")

                with _req(base + "/api/stop?key=" + token, method="POST", body={}) as resp:
                    self.assertEqual(json.loads(resp.read().decode("utf-8"))["pipeline_state"], "stopped")

                # Files were NOT moved on disk
                self.assertTrue((root / "notes.md").is_file())
            finally:
                server.shutdown()
                server.server_close()

    def test_stop_cancels_active_stage4_ai_cli_immediately_without_deadlock(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "notes.md").write_text("# Doc\n", encoding="utf-8")
            server, token = create_ui_server(root, port=0)
            host, port = server.server_address
            t = threading.Thread(target=server.serve_forever, daemon=True)
            t.start()
            try:
                base = "http://%s:%d" % (host, port)
                with _req(
                    base + "/api/node-config?key=" + token,
                    method="POST",
                    body={"ai_cli_cmd": [sys.executable, "-c", "import time; time.sleep(10)"]},
                ) as resp:
                    self.assertEqual(resp.status, 200)

                ai_result = {}
                def run_stage4():
                    with _req(base + "/api/run-ai?key=" + token, method="POST", body={}) as r:
                        ai_result["data"] = json.loads(r.read().decode("utf-8"))

                bg = threading.Thread(target=run_stage4, daemon=True)
                bg.start()
                time.sleep(0.15)

                t0 = time.monotonic()
                with _req(base + "/api/stop?key=" + token, method="POST", body={}) as resp:
                    stop_data = json.loads(resp.read().decode("utf-8"))
                elapsed = time.monotonic() - t0
                bg.join(timeout=3.0)

                self.assertLess(elapsed, 1.0)
                self.assertEqual(stop_data["pipeline_state"], "stopped")
                self.assertTrue(ai_result["data"]["ai_last_run"]["cancelled"])
            finally:
                server.shutdown()
                server.server_close()

    def test_html_includes_ai_cli_cmd_and_lookup_queue_controls(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "mystery.xyz").write_bytes(b"\x01\x02\x03\x04")
            server, token = create_ui_server(root, port=0)
            host, port = server.server_address
            t = threading.Thread(target=server.serve_forever, daemon=True)
            t.start()
            try:
                base = "http://%s:%d" % (host, port)
                with _req(base + "/?key=" + token) as resp:
                    html = resp.read().decode("utf-8")
                self.assertIn("cfg-aicli", html)
                self.assertIn("/api/lookup", html)
                self.assertIn("/api/run-ai", html)

                with _req(base + "/api/scan?key=" + token, method="POST", body={"use_vlm": False}) as resp:
                    state = json.loads(resp.read().decode("utf-8"))
                fid = state["lookup_queue"][0]["id"]
                with _req(base + "/api/lookup?key=" + token, method="POST", body={"action": "approve", "file_id": fid}) as resp:
                    st2 = json.loads(resp.read().decode("utf-8"))
                self.assertEqual(st2["lookup_queue"][0]["status"], "approved")
            finally:
                server.shutdown()
                server.server_close()

    def test_themes_dropzone_and_self_learning_endpoints(self):
        import base64
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            server, token = create_ui_server(root, port=0)
            host, port = server.server_address
            t = threading.Thread(target=server.serve_forever, daemon=True)
            t.start()
            try:
                base = "http://%s:%d" % (host, port)
                with _req(base + "/?key=" + token) as resp:
                    html = resp.read().decode("utf-8")
                for theme in (
                    "scifi", "robotic", "natural", "oceanic", "beachy",
                    "meditative", "creative", "river",
                    "blockchain", "cryptograph",
                    "gmail_light", "gmail_dark", "gmail_soft", "custom",
                ):
                    self.assertIn(theme, html)

                self.assertIn("theme-menu", html)
                self.assertIn("toggleCanvasLayout", html)
                self.assertIn("minimizeAllWindows", html)
                self.assertIn("swapDockSide", html)
                self.assertIn("ai-provider", html)
                self.assertIn("live-nudge", html)
                self.assertIn("analyzeLogsWithAi", html)

                # Switch theme and canvas layout (horizontal <-> vertical) via API
                with _req(base + "/api/node-config?key=" + token, method="POST", body={"ui_theme": "blockchain", "canvas_layout": "vertical"}) as resp:
                    st_bc = json.loads(resp.read().decode("utf-8"))
                self.assertEqual(st_bc["policy"]["ui_theme"], "blockchain")
                self.assertEqual(st_bc["policy"]["canvas_layout"], "vertical")

                with _req(
                    base + "/api/node-config?key=" + token,
                    method="POST",
                    body={
                        "ui_theme": "custom",
                        "custom_theme": {"bg": "#101218", "accent": "#10b981", "pattern": "hex", "glass": "neu"},
                    },
                ) as resp:
                    st = json.loads(resp.read().decode("utf-8"))
                self.assertEqual(st["policy"]["ui_theme"], "custom")
                self.assertEqual(st["policy"]["custom_theme"]["pattern"], "hex")

                # Reject non-hex CSS injection attempts in custom_theme
                with self.assertRaises(urllib.error.HTTPError) as ctx:
                    _req(base + "/api/node-config?key=" + token, method="POST", body={"custom_theme": {"bg": "red;url(x)"}})
                self.assertEqual(ctx.exception.code, 400)

                # Drop a file into Inbox_Drop via /api/drop
                b64 = base64.b64encode(b"# Shrimp Notes\nCherry shrimp care\n").decode("ascii")
                with _req(
                    base + "/api/drop?key=" + token,
                    method="POST",
                    body={"files": [{"name": "dropped_shrimp.md", "content_b64": b64}]},
                ) as resp:
                    st_drop = json.loads(resp.read().decode("utf-8"))
                self.assertTrue((root / "Inbox_Drop" / "dropped_shrimp.md").is_file())
                self.assertEqual(len(st_drop["files"]), 1)
                fid = st_drop["files"][0]["id"]

                # Teach correction via /api/learn
                with _req(
                    base + "/api/learn?key=" + token,
                    method="POST",
                    body={"file_id": fid, "wrong_label": "Documents", "right_label": "Aquarium-Shrimp"},
                ) as resp:
                    st_learn = json.loads(resp.read().decode("utf-8"))
                self.assertGreaterEqual(len(st_learn["learned_rules"]), 1)
                self.assertTrue((root / ".aifm" / "AI_CONTEXT.md").is_file())

                # Upload a whole folder structure via rel_path on /api/drop
                with _req(
                    base + "/api/drop?key=" + token,
                    method="POST",
                    body={"use_vlm": False, "files": [{"name": "shrimp_macro.png", "rel_path": "TripFolder/shrimp_macro.png", "content_b64": b64}]},
                ) as resp:
                    st_folder = json.loads(resp.read().decode("utf-8"))
                self.assertTrue((root / "Inbox_Drop" / "TripFolder" / "shrimp_macro.png").is_file())
                self.assertGreaterEqual(len(st_folder["suggestions"]), 1)

                # Chat translates gibberish without modifying disk, then /api/organize enforces permission
                with _req(
                    base + "/api/chat?key=" + token,
                    method="POST",
                    body={"message": "kepp al shrmp pics in fldr AquariumBundle & creat sumry.md"},
                ) as resp:
                    chat_res = json.loads(resp.read().decode("utf-8"))
                self.assertTrue(chat_res["requires_permission"])
                self.assertGreaterEqual(len(chat_res["proposed_operations"]), 1)

                with self.assertRaises(urllib.error.HTTPError) as perm_err:
                    _req(
                        base + "/api/organize?key=" + token,
                        method="POST",
                        body={"operations": chat_res["proposed_operations"], "approved": False},
                    )
                self.assertEqual(perm_err.exception.code, 403)

                with _req(
                    base + "/api/organize?key=" + token,
                    method="POST",
                    body={"operations": chat_res["proposed_operations"], "approved": True},
                ) as resp:
                    st_org = json.loads(resp.read().decode("utf-8"))
                self.assertTrue((root / "AquariumBundle" / "sumry.md").is_file())
                self.assertGreaterEqual(len(st_org["organize_result"]["created_dirs"]), 1)

                # Switch workspace to a new local folder safely via /api/workspace
                with tempfile.TemporaryDirectory() as other_tmp:
                    other = Path(other_tmp)
                    (other / "hello.txt").write_text("hi\n", encoding="utf-8")
                    with _req(base + "/api/workspace?key=" + token, method="POST", body={"path": str(other)}) as resp:
                        st_ws = json.loads(resp.read().decode("utf-8"))
                    self.assertEqual(len(st_ws["files"]), 1)
                    self.assertEqual(st_ws["files"][0]["path"], "hello.txt")

                    # Safe thumbnails & downloaded_videos metadata + NSFW thumb rejection + AI providers
                    vid_dir = other / "downloaded_videos"
                    vid_dir.mkdir(exist_ok=True)
                    (vid_dir / "python_cli_tutorial.mp4").write_bytes(b"\x00\x00\x00\x18ftypmp42\x00\x00\x00\x00mp42isom")
                    (vid_dir / "nsfw_secret_clip.mp4").write_bytes(b"\x00\x00\x00\x18ftypmp42\x00\x00\x00\x00mp42isom")
                    with _req(base + "/api/scan?key=" + token, method="POST", body={"use_vlm": False}) as resp:
                        st_vid = json.loads(resp.read().decode("utf-8"))
                    self.assertEqual(st_vid["vault_locked_count"], 1)
                    self.assertEqual(len(st_vid["goal_progress"]["vault_slots"]), 1)
                    vid_item = next(f for f in st_vid["files"] if "python_cli_tutorial" in f["path"])
                    self.assertEqual(vid_item["topic"], "Tutorials-Courses")
                    self.assertIn("tutorial", vid_item["tags"])

                    with _req(base + "/api/thumb?id=" + vid_item["id"] + "&key=" + token) as resp:
                        self.assertEqual(resp.status, 200)
                        self.assertIn("image/", resp.headers.get("Content-Type", ""))

                    with self.assertRaises(urllib.error.HTTPError) as thumb_err:
                        _req(base + "/api/thumb?id=nonexistent_or_nsfw&key=" + token)
                    self.assertEqual(thumb_err.exception.code, 403)

                    with _req(base + "/api/providers?key=" + token) as resp:
                        provs = json.loads(resp.read().decode("utf-8"))["providers"]
                    self.assertTrue(any(p["id"] == "openrouter" for p in provs))

                    with self.assertRaises(urllib.error.HTTPError) as ext_err:
                        _req(
                            base + "/api/ai-chat?key=" + token,
                            method="POST",
                            body={"provider": "openrouter", "message": "tag videos", "external_approved": False},
                        )
                    self.assertEqual(ext_err.exception.code, 403)

                    with _req(
                        base + "/api/ai-chat?key=" + token,
                        method="POST",
                        body={"provider": "local_offline", "message": "kepp tutorial videos in fldr Courses"},
                    ) as resp:
                        ai_res = json.loads(resp.read().decode("utf-8"))
                    self.assertTrue(ai_res["requires_permission"])
                    self.assertGreaterEqual(len(ai_res["proposed_operations"]), 1)

                    # Activity logs redacted & AI-consumable + async scan progress
                    with _req(base + "/api/logs?key=" + token) as resp:
                        logs_data = json.loads(resp.read().decode("utf-8"))
                    self.assertGreaterEqual(len(logs_data["logs"]), 1)
                    self.assertNotIn("nsfw_secret_clip.mp4", json.dumps(logs_data))

                    with _req(
                        base + "/api/ai-chat?key=" + token,
                        method="POST",
                        body={"provider": "local_offline", "message": "fix warnings", "include_logs": True},
                    ) as resp:
                        ai_log_res = json.loads(resp.read().decode("utf-8"))
                    self.assertTrue(ai_log_res["requires_permission"])

                    with _req(base + "/api/scan?key=" + token, method="POST", body={"use_vlm": False, "async": True}) as resp:
                        self.assertIn(resp.status, (200, 202))
                    for _ in range(30):
                        with _req(base + "/api/state?key=" + token) as resp:
                            st_poll = json.loads(resp.read().decode("utf-8"))
                        if not st_poll["progress"]["active"]:
                            break
                        time.sleep(0.05)
                    self.assertFalse(st_poll["progress"]["active"])
                    self.assertIn("Done:", st_poll["progress"]["nudge"])

                    with _req(base + "/api/logs/clear?key=" + token, method="POST", body={}) as resp:
                        cleared = json.loads(resp.read().decode("utf-8"))
                    self.assertEqual(cleared["activity_logs"], [])
            finally:
                server.shutdown()
                server.server_close()


if __name__ == "__main__":
    unittest.main()
