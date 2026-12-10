import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from aifm.ai_providers import invoke_ai_assistant, list_providers


class TestAiProviders(unittest.TestCase):
    def setUp(self):
        self.files = [
            {
                "id": "v1",
                "path": "downloaded_videos/shrimp_tank_tour.mp4",
                "category": "audio_video",
                "topic": "Aquarium-Shrimp",
                "tags": ["shrimp", "video"],
                "description": "Video tour of cherry shrimp aquarium",
                "nsfw": False,
            }
        ]

    def test_lists_local_and_cloud_providers_without_leaking_secrets(self):
        with patch.dict("os.environ", {"OPENROUTER_API_KEY": "sk-secret-do-not-expose"}):
            providers = list_providers()
            ids = {p["id"]: p for p in providers}
            for pid in ("local_offline", "ollama", "claude_code", "gemini_cli", "antigravity", "openrouter", "anthropic_api", "gemini_api"):
                self.assertIn(pid, ids)
            self.assertTrue(ids["openrouter"]["env_key_configured"])
            self.assertNotIn("sk-secret-do-not-expose", str(providers))

    def test_external_provider_requires_explicit_consent_and_blocks_nsfw(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            aifm_dir = root / ".aifm"
            # Without external_approved=True, external API refuses to run
            with self.assertRaises(PermissionError):
                invoke_ai_assistant(
                    "openrouter",
                    "organize downloaded videos",
                    root,
                    aifm_dir,
                    self.files,
                    external_approved=False,
                )

            # NSFW file blocked even on local_offline
            nsfw_files = [dict(self.files[0], nsfw=True)]
            with self.assertRaises(PermissionError):
                invoke_ai_assistant("local_offline", "tag videos", root, aifm_dir, nsfw_files)

    def test_local_offline_and_openrouter_mock_return_permissioned_recommendations(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            aifm_dir = root / ".aifm"
            res = invoke_ai_assistant(
                "local_offline",
                "kepp downloaded videos in fldr Shrimp_Videos",
                root,
                aifm_dir,
                self.files,
            )
            self.assertTrue(res["requires_permission"])
            self.assertGreaterEqual(len(res["proposed_operations"]), 1)
            self.assertGreaterEqual(len(res["recommendations"]), 1)

            with patch("aifm.ai_providers._call_http_json") as mock_http:
                mock_http.return_value = {"choices": [{"message": {"content": "Move shrimp_tank_tour.mp4 to Shrimp_Videos/"}}]}
                ext = invoke_ai_assistant(
                    "openrouter",
                    "organize shrimp video",
                    root,
                    aifm_dir,
                    self.files,
                    external_approved=True,
                    api_key="demo-key",
                )
                self.assertTrue(ext["live_used"])
                self.assertIn("Shrimp_Videos", ext["reply"])


if __name__ == "__main__":
    unittest.main()
