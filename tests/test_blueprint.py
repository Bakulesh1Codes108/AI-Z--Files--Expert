import json
import tempfile
import unittest
from pathlib import Path

from aifm.blueprint import generate_blueprint


class TestBlueprint(unittest.TestCase):
    def test_documentary_blueprint_orders_non_nsfw_clips_images_and_ffmpeg_recipe(self):
        with tempfile.TemporaryDirectory() as tmp:
            aifm_dir = Path(tmp) / ".aifm"
            public_files = [
                {
                    "id": "f_vid1",
                    "path": "shrimp_clip.mp4",
                    "category": "audio_video",
                    "topic": "Aquarium-Shrimp",
                    "description": "Video file; 1920x1080; 12.0s; motion=calm",
                    "mtime": "2026-12-01T10:00:00+00:00",
                    "nsfw": False,
                    "video": {"duration_sec": 12.0, "scenes": [{"time_sec": 0.0, "labels": ["shrimp"]}]},
                },
                {
                    "id": "f_img1",
                    "path": "tank_overview.jpg",
                    "category": "images",
                    "topic": "Aquarium-Shrimp",
                    "description": "Image (4000x3000): Planted tank",
                    "mtime": "2026-12-01T10:05:00+00:00",
                    "nsfw": False,
                },
                {
                    "id": "f_doc1",
                    "path": "script_notes.md",
                    "category": "docs",
                    "topic": "Aquarium-Shrimp",
                    "description": "Text/code: # Shrimp Care Narration",
                    "mtime": "2026-12-01T10:10:00+00:00",
                    "nsfw": False,
                },
            ]
            bp_json, bp_md = generate_blueprint("documentary", public_files, {}, aifm_dir)
            self.assertTrue(bp_json.is_file())
            self.assertTrue(bp_md.is_file())

            data = json.loads(bp_json.read_text(encoding="utf-8"))
            self.assertEqual(data["goal"], "documentary")
            self.assertGreaterEqual(len(data["chapters"]), 1)
            self.assertTrue(any("sips" in s or "ffmpeg" in s for s in data["image_edit_suggestions"]))
            self.assertIn("ffmpeg", data["joint_video_command"])
            self.assertIn("shrimp_clip.mp4", bp_md.read_text(encoding="utf-8"))

    def test_blueprint_strictly_excludes_nsfw_items(self):
        with tempfile.TemporaryDirectory() as tmp:
            aifm_dir = Path(tmp) / ".aifm"
            nsfw_item = {
                "id": "f_bad",
                "path": "nsfw_clip.mp4",
                "category": "audio_video",
                "topic": "Private",
                "nsfw": True,
            }
            with self.assertRaises(PermissionError):
                generate_blueprint("course", [nsfw_item], {}, aifm_dir)


if __name__ == "__main__":
    unittest.main()
