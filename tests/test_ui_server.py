import json
import tempfile
import threading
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
                with self.assertRaises(urllib.error.HTTPError) as ctx:
                    _req(base + "/")
                self.assertEqual(ctx.exception.code, 403)

                with _req(base + "/?key=" + token) as resp:
                    self.assertEqual(resp.status, 200)
                    csp = resp.headers.get("Content-Security-Policy", "")
                    self.assertIn("default-src 'self'", csp)
                    html = resp.read().decode("utf-8")
                    self.assertNotIn("https://", html)
                    self.assertNotIn("http://", html)
                    self.assertIn("AI-Z Files Expert", html)
            finally:
                server.shutdown()
                server.server_close()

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


if __name__ == "__main__":
    unittest.main()
