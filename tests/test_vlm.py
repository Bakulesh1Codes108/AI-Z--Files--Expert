import json
import os
import stat
import sys
import tempfile
import unittest
from pathlib import Path

from aifm.vlm import classify_image, is_loopback_url


class TestVlm(unittest.TestCase):
    def test_rejects_non_loopback_ollama_url(self):
        self.assertTrue(is_loopback_url("http://127.0.0.1:11434/api/generate"))
        self.assertTrue(is_loopback_url("http://localhost:11434/api/generate"))
        self.assertTrue(is_loopback_url("http://[::1]:11434/api/generate"))
        self.assertFalse(is_loopback_url("https://api.example.com/v1"))
        self.assertFalse(is_loopback_url("http://192.168.1.50:11434"))
        self.assertFalse(is_loopback_url("file:///etc/passwd"))

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            img = root / "pic.png"
            img.write_bytes(b"\x89PNG\r\n\x1a\n")
            with self.assertRaises(ValueError):
                classify_image(
                    img,
                    "deadbeef",
                    root / ".aifm",
                    {"vlm_enabled": True, "ollama_url": "https://remote.example.com/api"},
                )

    def test_vlm_cache_hits_by_sha256_without_reinvoking_backend(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            img = root / "shrimp.jpg"
            img.write_bytes(b"\xff\xd8\xff\xe0")
            cache_dir = root / ".aifm"
            cache_dir.mkdir()
            cache_file = cache_dir / "vlm_cache.json"
            cache_file.write_text(
                json.dumps({
                    "abc123": {
                        "labels": ["shrimp", "aquarium"],
                        "description": "Red cherry shrimp in planted tank",
                        "nsfw_risk": False,
                        "backend": "ollama:moondream",
                    }
                }),
                encoding="utf-8",
            )

            result = classify_image(
                img,
                "abc123",
                cache_dir,
                {"vlm_enabled": True, "local_vision_hook": ["/nonexistent/should_not_run"]},
            )
            self.assertEqual(result["backend"], "cache")
            self.assertEqual(result["labels"], ["shrimp", "aquarium"])
            self.assertFalse(result["nsfw_risk"])

    def test_local_vision_hook_and_fallback_when_unavailable(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            img = root / "tank.png"
            img.write_bytes(b"\x89PNG\r\n\x1a\n")
            cache_dir = root / ".aifm"

            hook_script = root / "mock_vlm.py"
            hook_script.write_text(
                "import json, sys\n"
                "print(json.dumps({'labels': ['shrimp', 'aquarium'], "
                "'description': 'Freshwater shrimp tank', 'nsfw_risk': False}))\n",
                encoding="utf-8",
            )

            res = classify_image(
                img,
                "hash_tank",
                cache_dir,
                {
                    "vlm_enabled": True,
                    "local_vision_hook": [sys.executable, str(hook_script)],
                },
            )
            self.assertEqual(res["backend"], "hook")
            self.assertEqual(res["labels"], ["shrimp", "aquarium"])
            self.assertEqual(res["description"], "Freshwater shrimp tank")
            cache_mode = stat.S_IMODE(os.stat(str(cache_dir / "vlm_cache.json")).st_mode)
            self.assertEqual(cache_mode, 0o600)

            # Fallback when VLM disabled
            res_off = classify_image(img, "other_hash", cache_dir, {"vlm_enabled": False})
            self.assertEqual(res_off["backend"], "none")
            self.assertEqual(res_off["labels"], [])


if __name__ == "__main__":
    unittest.main()
