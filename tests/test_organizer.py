import tempfile
import unittest
from pathlib import Path

from aifm.organizer import (
    execute_organizer_operations,
    generate_file_suggestions,
    interpret_organizer_command,
)
from aifm.permissions import undo_last_apply


class TestOrganizer(unittest.TestCase):
    def setUp(self):
        self.sample_files = [
            {
                "id": "f1",
                "path": "cherry_shrimp.png",
                "category": "images",
                "topic": "Aquarium-Shrimp",
                "tags": ["shrimp", "aquarium"],
                "description": "Red cherry shrimp",
                "nsfw": False,
            },
            {
                "id": "f2",
                "path": "aquarium_clip.mp4",
                "category": "audio_video",
                "topic": "Aquarium-Shrimp",
                "tags": ["video", "shrimp"],
                "description": "Tank video clip",
                "nsfw": False,
            },
            {
                "id": "f3",
                "path": "family_picnic.jpg",
                "category": "images",
                "topic": "Family",
                "tags": ["family", "park"],
                "description": "Family picnic",
                "nsfw": False,
            },
        ]

    def test_interprets_gibberish_command_grounded_in_existing_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            res = interpret_organizer_command(
                "kepp al shrmp pics and vdo in new fldr Aquarm and creat fole shrimp_notes.md",
                self.sample_files,
                root,
            )
            self.assertTrue(res["requires_permission"])
            self.assertIn("Create/ensure folder", res["formatted_command"])
            matched_paths = [m["path"] for m in res["matched_files"]]
            self.assertIn("cherry_shrimp.png", matched_paths)
            self.assertIn("aquarium_clip.mp4", matched_paths)
            self.assertNotIn("family_picnic.jpg", matched_paths)
            ops = res["proposed_operations"]
            self.assertTrue(any(o["op"] == "mkdir" for o in ops))
            self.assertTrue(any(o["op"] == "create_file" and "shrimp_notes.md" in o["dest"] for o in ops))
            self.assertGreaterEqual(len(res["autocomplete_hints"]), 1)

    def test_generates_suggestions_from_existing_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            sugs = generate_file_suggestions(self.sample_files, Path(tmp))
            self.assertGreaterEqual(len(sugs), 2)
            self.assertIn("Aquarium-Shrimp", sugs[0]["title"])

    def test_execute_requires_explicit_permission_and_supports_undo(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            aifm_dir = root / ".aifm"
            (root / "cherry_shrimp.png").write_bytes(b"png")

            ops = [
                {"op": "mkdir", "dest": "Aquarium"},
                {"op": "move", "file_id": "f1", "source": "cherry_shrimp.png", "dest": "Aquarium/cherry_shrimp.png"},
                {"op": "create_file", "dest": "Aquarium/notes.md", "content": "# Notes\n"},
            ]
            with self.assertRaises(PermissionError):
                execute_organizer_operations(root, aifm_dir, ops, approved=False)

            out = execute_organizer_operations(root, aifm_dir, ops, approved=True)
            self.assertEqual(len(out["moved"]), 1)
            self.assertTrue((root / "Aquarium" / "cherry_shrimp.png").is_file())
            self.assertTrue((root / "Aquarium" / "notes.md").is_file())
            self.assertFalse((root / "cherry_shrimp.png").exists())

            undo_last_apply(root, aifm_dir)
            self.assertTrue((root / "cherry_shrimp.png").is_file())


if __name__ == "__main__":
    unittest.main()
